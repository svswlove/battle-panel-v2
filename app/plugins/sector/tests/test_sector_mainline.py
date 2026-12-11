# -*- coding: utf-8 -*-
"""sector 插件 · 0AMV 主线池与龙头/中军角色契约测试。"""

import importlib.util
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict

from fastapi import FastAPI
from fastapi.testclient import TestClient

PLUGIN_DIR = Path(__file__).resolve().parents[1]
BACKEND_PY = PLUGIN_DIR / "backend.py"
MAINLINE_JS = PLUGIN_DIR / "frontend" / "mainline_view.js"


def _load_backend():
    spec = importlib.util.spec_from_file_location("sector_backend_ml_test", BACKEND_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class _StubCtx:
    """最小只读 FakeCtx：按 panel_json('amv_mainline_latest') 提供主线产物。"""

    def __init__(self, paths: Dict[str, Path], panel_docs: Dict[str, Any] | None = None):
        self.paths = paths
        self.panel_docs = panel_docs or {}
        self.jsons = {"stock_names": {"date": "2026-10-05", "names": {"300308": "中际旭创", "300502": "新易盛"}}}

    def db_read(self, name: str) -> sqlite3.Connection:
        p = self.paths.get(name)
        if p is None or not Path(p).exists():
            raise FileNotFoundError(name)
        conn = sqlite3.connect(f"file:{str(p).replace(chr(92), '/')}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def json_read(self, name: str) -> Any:
        if name not in self.jsons:
            raise FileNotFoundError(name)
        return self.jsons[name]

    def panel_json(self, name: str) -> Any:
        if name not in self.panel_docs:
            raise FileNotFoundError(name)
        return self.panel_docs[name]

    def lib(self, name: str) -> Any:
        from app.core import paths as core_paths

        path = core_paths.lib_path(name)
        if path is None or not path.is_file():
            raise FileNotFoundError(name)
        spec = importlib.util.spec_from_file_location(f"_ml_test_lib_{name}", path)
        mod = importlib.util.module_from_spec(spec)
        parent = str(path.parent)
        inserted = parent not in sys.path
        if inserted:
            sys.path.append(parent)
        try:
            spec.loader.exec_module(mod)
        finally:
            if inserted and parent in sys.path:
                sys.path.remove(parent)
        return mod


def _make_minimal_dbs(tmp_path: Path) -> Dict[str, Path]:
    amv = tmp_path / "amv_board.db"
    c = sqlite3.connect(str(amv))
    c.execute("CREATE TABLE daily_total(date TEXT PRIMARY KEY, total REAL NOT NULL)")
    c.executemany("INSERT INTO daily_total VALUES(?,?)", [("2026-10-04", 1e11), ("2026-10-05", 1.1e11)])
    c.execute(
        "CREATE TABLE sector_meta(level TEXT, code TEXT, name TEXT, l1 TEXT, "
        "exclude INTEGER DEFAULT 0, is_unmap INTEGER DEFAULT 0, level_num INTEGER, ord INTEGER, PRIMARY KEY(level,code))"
    )
    c.execute("INSERT INTO sector_meta VALUES('L2','881101.TI','种植业与林业','农林牧渔',0,0,2,0)")
    c.execute("CREATE TABLE stock_amv(date TEXT, stock TEXT, amv REAL, PRIMARY KEY(date,stock))")
    c.executemany(
        "INSERT INTO stock_amv VALUES(?,?,?)",
        [("2026-10-05", "300308", 1e9), ("2026-10-05", "300502", 5e8),
         ("2026-10-04", "300308", 9e8), ("2026-10-04", "300502", 4e8)],
    )
    c.execute("CREATE TABLE stock_flow(date TEXT, stock_code TEXT, main_flow REAL, PRIMARY KEY(date,stock_code))")
    c.execute("INSERT INTO stock_flow VALUES('2026-10-05','300308',10.0)")
    c.commit()
    c.close()

    ths = tmp_path / "ths_board.db"
    c2 = sqlite3.connect(str(ths))
    c2.execute("CREATE TABLE board(code TEXT PRIMARY KEY, name TEXT, sw_level INTEGER, l1 TEXT, l1_src TEXT, n_members INTEGER, updated_at TEXT)")
    c2.execute("INSERT INTO board VALUES('881101.TI','种植业与林业',2,'农林牧渔','sw',2,'2026-10-05')")
    c2.execute("CREATE TABLE concept(code TEXT PRIMARY KEY, name TEXT, n_members INTEGER, updated_at TEXT)")
    c2.execute("CREATE TABLE broad_index(code TEXT PRIMARY KEY, name TEXT, n_members INTEGER, updated_at TEXT)")
    c2.execute("CREATE TABLE board_member(board_code TEXT, stock TEXT, PRIMARY KEY(board_code,stock))")
    c2.executemany("INSERT INTO board_member VALUES(?,?)", [("881101.TI", "300308"), ("881101.TI", "300502")])
    c2.execute("CREATE TABLE concept_member(concept_code TEXT, stock TEXT, PRIMARY KEY(concept_code,stock))")
    c2.execute("CREATE TABLE broad_index_member(index_code TEXT, stock TEXT, PRIMARY KEY(index_code,stock))")
    c2.commit()
    c2.close()

    sig = tmp_path / "buy_signal.db"
    c3 = sqlite3.connect(str(sig))
    c3.execute("CREATE TABLE stock_signal(stock TEXT PRIMARY KEY, daily_date TEXT, daily_sigs TEXT, weekly_date TEXT, weekly_sigs TEXT)")
    c3.commit()
    c3.close()
    return {"amv_board.db": amv, "ths_board.db": ths, "buy_signal.db": sig}


def test_mainline_missing_artifact_degrades_gracefully(tmp_path: Path) -> None:
    backend = _load_backend()
    app = FastAPI()
    app.include_router(backend.register(_StubCtx(_make_minimal_dbs(tmp_path), panel_docs={})), prefix="/api/p/sector")
    client = TestClient(app)

    r = client.get("/api/p/sector/mainline")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is False
    assert body["sectors"] == []
    assert body["by_code"] == {}


def test_mainline_route_and_members_enrichment(tmp_path: Path) -> None:
    backend = _load_backend()
    ml_doc = {
        "meta": {
            "asof": "2026-10-05",
            "generated_at": "2026-10-05T18:00:00",
            "amv_regime": {"state": "多", "asof": "2026-10-05"},
            "counts": {"S": 1, "A": 0, "B": 0, "C": 0, "D": 0},
            "by_level_counts": {"L2": {"S": 1}},
        },
        "sectors": [
            {
                "code": "881101.TI",
                "name": "种植业与林业",
                "level": "L2",
                "grade": "S",
                "state": "MAIN_ACCEL",
                "label": "主升",
                "badge_key": "accel",
                "mainline_score": 86.2,
                "days_in_pool": 4,
                "leaders": [{"code6": "300308", "name": "中际旭创", "zt_15d": 2, "streak": 2}],
                "core_mids": [{"code6": "300502", "name": "新易盛", "rel_w_pct": 12.5}],
            }
        ],
        "by_code": {
            "881101.TI": {
                "code": "881101.TI",
                "name": "种植业与林业",
                "level": "L2",
                "grade": "S",
                "state": "MAIN_ACCEL",
                "label": "主升",
                "badge_key": "accel",
                "reason": "S级主升测试",
                "mainline_score": 86.2,
                "days_in_pool": 4,
                "cooldown_left": 0,
            }
        },
        "sector_roles": {
            "881101.TI": {
                "300308": {"tier": "TIER1_EMO_LEADER", "label": "龙头", "key": "leader", "reason": "涨停龙头"},
                "300502": {"tier": "TIER2_CORE_MID", "label": "中军", "key": "core", "reason": "权重中军"},
            }
        },
        "stock_summary": {},
    }
    app = FastAPI()
    app.include_router(
        backend.register(_StubCtx(_make_minimal_dbs(tmp_path), {"amv_mainline_latest": ml_doc})),
        prefix="/api/p/sector",
    )
    client = TestClient(app)

    r_ml = client.get("/api/p/sector/mainline?level=L2")
    assert r_ml.status_code == 200
    ml = r_ml.json()
    assert ml["available"] is True
    assert ml["amv_regime"]["state"] == "多"
    assert len(ml["sectors"]) == 1
    assert ml["by_code"]["881101.TI"]["badge_key"] == "accel"

    r_mem = client.get("/api/p/sector/members/881101.TI?full=1&period=3")
    assert r_mem.status_code == 200
    mem = r_mem.json()
    assert mem["sector_mainline"]["grade"] == "S"
    by_code = {row["stock_code"]: row for row in mem["rows"]}
    assert by_code["300308"]["role"]["key"] == "leader"
    assert by_code["300502"]["role"]["key"] == "core"


def test_mainline_view_js_zero_hex_and_line_limit() -> None:
    src = MAINLINE_JS.read_text(encoding="utf-8")
    lines = src.splitlines()
    assert len(lines) <= 700, f"mainline_view.js 超过 700 行上限：{len(lines)}"
    assert "#" not in src and "rgba(" not in src, "mainline_view.js 禁止硬编码色值"


def test_combat_table_filters_and_crescent_border_fix() -> None:
    legacy_css = (PLUGIN_DIR / "frontend" / "legacy.css.js").read_text(encoding="utf-8")
    frontend_js = (PLUGIN_DIR / "frontend.js").read_text(encoding="utf-8")
    board_ui = (PLUGIN_DIR / "frontend" / "board_ui.js").read_text(encoding="utf-8")
    board_js = (PLUGIN_DIR / "frontend" / "board.js").read_text(encoding="utf-8")
    detail_render = (PLUGIN_DIR / "frontend" / "detail_render.js").read_text(encoding="utf-8")
    detail_js = (PLUGIN_DIR / "frontend" / "detail.js").read_text(encoding="utf-8")
    ml_js = MAINLINE_JS.read_text(encoding="utf-8")

    assert ".sector-card .seg-btn + .seg-btn{border-left:1px" not in legacy_css
    assert ".sector-card .seg-btn + .seg-btn{border-left:0}" in legacy_css
    assert "this.view = 'mainline'" in frontend_js
    assert "'主线作战'" in frontend_js and "'资金异动'" in frontend_js
    for label in ("仅主线", "剔走坏"):
        assert label in board_ui
    for removed in ("剔虚涨", "仅齐升", "虚涨"):
        assert removed not in board_ui
    assert "c.stSeg.hidden = hidden" in board_ui
    assert "c.boardCtrls.hidden = isMl" in board_ui
    for token in ("'active'", "'no_broken'"):
        assert token in board_js
    assert "STG_CSS" not in board_js and "stgTip" not in board_js
    assert "stgBadge" not in detail_render and "stgBadge" not in detail_js
    assert ".ml-hero" in ml_js and ".ml-toolbar" in ml_js and "white-space:nowrap" in ml_js
    assert "去重折叠" in ml_js and ".ml-cl-pill" in ml_js


def test_mainline_concept_clusters_and_true_cluster_enrichment(tmp_path: Path) -> None:
    backend = _load_backend()
    ml_doc = {
        "meta": {
            "asof": "2026-12-10",
            "generated_at": "2026-12-10T18:00:00",
            "amv_regime": {"state": "空", "asof": "2026-12-10"},
            "counts": {"S": 2, "A": 0, "B": 0, "C": 0, "D": 0},
            "by_level_counts": {"CONCEPT": {"S": 2}},
        },
        "sectors": [
            {"code": "885001.TI", "name": "量子安全", "level": "CONCEPT", "grade": "S", "state": "MAIN_ACCEL", "label": "主升", "badge_key": "accel", "mainline_score": 94.1, "days_in_pool": 3, "leaders": [], "core_mids": []},
            {"code": "885002.TI", "name": "网络安全", "level": "CONCEPT", "grade": "S", "state": "MAIN_ACCEL", "label": "主升", "badge_key": "accel", "mainline_score": 93.5, "days_in_pool": 3, "leaders": [], "core_mids": []},
        ],
        "by_code": {
            "885001.TI": {"code": "885001.TI", "name": "量子安全", "level": "CONCEPT", "grade": "S", "state": "MAIN_ACCEL", "label": "主升", "badge_key": "accel", "mainline_score": 94.1},
        },
        "sector_roles": {},
        "stock_summary": {
            "300308": {
                "role_key": "follower",
                "true_cluster": {"code": "885001.TI", "name": "量子安全", "ew20": 0.82, "c60": 0.65, "cohit": 0.70, "is_implicit": True},
            }
        },
        "concept_clusters": [
            {
                "cluster_id": "CL_885001.TI",
                "rep_code": "885001.TI",
                "rep_name": "量子安全",
                "cluster_size": 2,
                "member_codes": ["885001.TI", "885002.TI"],
                "members": [
                    {"code": "885001.TI", "name": "量子安全", "grade": "S", "mainline_score": 94.1, "pct": 3.2},
                    {"code": "885002.TI", "name": "网络安全", "grade": "S", "mainline_score": 93.5, "pct": 3.0},
                ],
            }
        ],
        "concept_to_cluster": {"885001.TI": "CL_885001.TI", "885002.TI": "CL_885001.TI"},
    }
    app = FastAPI()
    app.include_router(
        backend.register(_StubCtx(_make_minimal_dbs(tmp_path), {"amv_mainline_latest": ml_doc})),
        prefix="/api/p/sector",
    )
    client = TestClient(app)

    r_all = client.get("/api/p/sector/mainline?level=CONCEPT")
    assert r_all.status_code == 200
    body = r_all.json()
    assert len(body["concept_clusters"]) == 1
    assert body["concept_to_cluster"]["885002.TI"] == "CL_885001.TI"

    r_l2 = client.get("/api/p/sector/mainline?level=L2")
    assert r_l2.status_code == 200
    assert r_l2.json()["concept_clusters"] == []

    r_mem = client.get("/api/p/sector/members/881101.TI?full=1&period=3")
    assert r_mem.status_code == 200
    by_code = {row["stock_code"]: row for row in r_mem.json()["rows"]}
    assert by_code["300308"]["true_cluster"]["name"] == "量子安全"
    assert by_code["300308"]["true_cluster"]["is_implicit"] is True


def test_mainline_v3_js_zero_hex_and_line_limit() -> None:
    v3_js = PLUGIN_DIR / "frontend" / "mainline_v3.js"
    src = v3_js.read_text(encoding="utf-8")
    lines = src.splitlines()
    assert len(lines) <= 500, f"mainline_v3.js 超过 500 行上限：{len(lines)}"
    assert "#" not in src and "rgba(" not in src, "mainline_v3.js 禁止硬编码色值或裸 #"


def test_mainline_v3_preferred_and_v2_override(tmp_path: Path) -> None:
    backend = _load_backend()
    v2_doc = {
        "meta": {"asof": "2026-10-05", "amv_regime": {"state": "多", "asof": "2026-10-05"}, "counts": {"S": 1}},
        "sectors": [{"code": "881101.TI", "name": "种植业与林业", "level": "L2", "grade": "S", "label": "主升", "badge_key": "accel", "mainline_score": 80.0}],
        "by_code": {"881101.TI": {"code": "881101.TI", "name": "种植业与林业", "level": "L2", "grade": "S", "label": "主升", "badge_key": "accel", "mainline_score": 80.0}},
        "sector_roles": {},
        "stock_summary": {},
    }
    v3_doc = {
        "meta": {
            "asof": "2026-10-05",
            "v3_engine_version": "ml_v3_prod_1.0",
            "amv_regime": {"state": "空", "asof": "2026-10-05"},
            "mkt_state3": "转换",
            "counts": {"S": 1, "A": 0, "B": 0, "C": 0, "D": 0},
            "lifecycle_counts": {"CROWDED_WARN": 1},
            "parasite_blocked_concepts": 42,
        },
        "macro_themes": [
            {
                "theme_id": "TH_01",
                "rank": 1,
                "theme_name": "种植·农业",
                "theme_grade": "S",
                "theme_score": 88.5,
                "theme_pct": 2.4,
                "lifecycle_stage": "CROWDED_WARN",
                "lifecycle_cn": "高位拥挤预警",
                "crowd_score": 71.2,
                "crowd_warn": True,
                "echelon_health": 84.0,
                "echelon_label": "梯队齐涨",
                "l2_sectors": [{"code": "881101.TI", "name": "种植业与林业", "grade": "S", "score": 88.5, "pct": 2.4}],
                "l3_sectors": [],
                "core_concepts": [],
                "folded_parasite_concepts": ["蹭热度概念A"],
                "u40_leaders": [{"code6": "300308", "name": "中际旭创", "streak": 2, "zt_15d": 3, "pct": 5.1, "leader_ew20": 0.72, "is_micro_cap": False}],
                "micro_cap_leaders": [],
                "core_mids": [{"code6": "300502", "name": "新易盛", "rel_w_pct": 12.5, "pct": 3.2, "leader_ew20": 0.65, "bias_ma20": 4.2}],
            }
        ],
        "sectors": [
            {
                "code": "881101.TI",
                "name": "种植业与林业",
                "level": "L2",
                "grade": "S",
                "state": "ACCELERATING",
                "label": "拥挤",
                "badge_key": "accel",
                "lifecycle_stage": "CROWDED_WARN",
                "lifecycle_cn": "高位拥挤预警",
                "crowd_score": 71.2,
                "crowd_warn": True,
                "ex_topK_breadth": 0.68,
                "echelon_health": 84.0,
                "echelon_label": "梯队齐涨",
                "macro_theme_id": "TH_01",
                "macro_theme_name": "种植·农业",
                "mainline_score": 88.5,
                "days_in_pool": 6,
                "leaders": [],
                "core_mids": [],
            }
        ],
        "by_code": {
            "881101.TI": {
                "code": "881101.TI",
                "name": "种植业与林业",
                "level": "L2",
                "grade": "S",
                "state": "ACCELERATING",
                "label": "拥挤",
                "badge_key": "accel",
                "reason": "S级高位拥挤预警",
                "mainline_score": 88.5,
                "days_in_pool": 6,
                "cooldown_left": 0,
                "lifecycle_stage": "CROWDED_WARN",
                "lifecycle_cn": "高位拥挤预警",
                "crowd_score": 71.2,
                "crowd_warn": True,
                "ex_topK_breadth": 0.68,
                "echelon_health": 84.0,
                "echelon_label": "梯队齐涨",
                "macro_theme_id": "TH_01",
                "macro_theme_name": "种植·农业",
            }
        },
        "sector_roles": {
            "881101.TI": {
                "300308": {"tier": "TIER1_UP_LEADER", "label": "龙头(微)", "key": "leader", "is_micro_cap": True, "leader_ew20": 0.72, "reason": "微盘警示龙"},
                "300502": {"tier": "TIER2_WEIGHT_LEADER", "label": "中军", "key": "core", "is_micro_cap": False, "leader_ew20": 0.65, "reason": "容量中军"},
            }
        },
        "stock_summary": {},
    }
    app = FastAPI()
    app.include_router(
        backend.register(_StubCtx(_make_minimal_dbs(tmp_path), {"amv_mainline_latest": v2_doc, "amv_mainline_v3_latest": v3_doc})),
        prefix="/api/p/sector",
    )
    client = TestClient(app)

    r_auto = client.get("/api/p/sector/mainline")
    assert r_auto.status_code == 200
    d3 = r_auto.json()
    assert d3["version"] == "v3"
    assert d3["mkt_state3"] == "转换"
    assert d3["parasite_blocked_concepts"] == 42
    assert len(d3["macro_themes"]) == 1
    assert d3["macro_themes"][0]["theme_name"] == "种植·农业"
    assert d3["by_code"]["881101.TI"]["crowd_warn"] is True

    r_v2 = client.get("/api/p/sector/mainline?ver=v2")
    assert r_v2.status_code == 200
    assert r_v2.json()["version"] == "v2"
    assert r_v2.json()["macro_themes"] == []

    r_v3 = client.get("/api/p/sector/mainline_v3")
    assert r_v3.status_code == 200
    assert r_v3.json()["version"] == "v3"

    r_mem = client.get("/api/p/sector/members/881101.TI?full=1&period=3")
    assert r_mem.status_code == 200
    mem = r_mem.json()
    assert mem["sector_mainline"]["lifecycle_stage"] == "CROWDED_WARN"
    assert mem["sector_mainline"]["echelon_label"] == "梯队齐涨"
    by_stk = {r["stock_code"]: r for r in mem["rows"]}
    assert by_stk["300308"]["role"]["is_micro_cap"] is True


def test_mainline_v3_live_overlay_on_macro_themes(tmp_path: Path, monkeypatch) -> None:
    backend = _load_backend()
    v3_doc = {
        "meta": {"asof": "2026-10-05", "v3_engine_version": "ml_v3_prod_1.0", "amv_regime": {"state": "多"}},
        "macro_themes": [
            {
                "theme_id": "TH_01",
                "rank": 1,
                "theme_name": "测试赛道",
                "theme_grade": "S",
                "theme_score": 90.0,
                "theme_pct": 1.0,
                "l2_sectors": [{"code": "881101.TI", "name": "种植业与林业", "grade": "S", "score": 90.0, "pct": 1.0}],
                "l3_sectors": [],
                "core_concepts": [],
                "u40_leaders": [{"code6": "300308", "name": "中际旭创", "pct": 1.0}],
                "micro_cap_leaders": [],
                "core_mids": [{"code6": "300502", "name": "新易盛", "pct": 0.5}],
            }
        ],
        "sectors": [],
        "by_code": {},
        "sector_roles": {},
        "stock_summary": {},
    }
    monkeypatch.setattr(
        backend._mainline._live_pct,
        "get_board_live_pct",
        lambda ctx, asof, extra_codes=None: (
            {"881101.TI": 4.56},
            "intraday",
            {
                "date": "2026-10-06",
                "asof": "2026-10-06 10:30:00",
                "quote_index": {"300308": {"pct": 7.89}, "300502": {"pct": 3.21}},
            },
        ),
    )
    monkeypatch.setattr(
        backend._mainline._live_pct,
        "quote_pct",
        lambda rec: rec.get("pct") if isinstance(rec, dict) else None,
    )
    app = FastAPI()
    app.include_router(
        backend.register(_StubCtx(_make_minimal_dbs(tmp_path), {"amv_mainline_v3_latest": v3_doc})),
        prefix="/api/p/sector",
    )
    client = TestClient(app)
    r = client.get("/api/p/sector/mainline")
    assert r.status_code == 200
    d = r.json()
    assert d["live_pct_applied"] is True
    th = d["macro_themes"][0]
    assert th["l2_sectors"][0]["pct"] == 4.56
    assert th["theme_pct"] == 4.56
    assert th["u40_leaders"][0]["pct"] == 7.89
    assert th["core_mids"][0]["pct"] == 3.21
