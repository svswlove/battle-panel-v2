# -*- coding: utf-8 -*-
"""0AMV 主线雷达 v3 开源/Demo 工具链单测（契约对齐 / 降级计算 / 写盘护栏 / 脱敏守门）。"""
from __future__ import annotations

import ast
import importlib.util
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

TOOLS_DIR = Path(__file__).resolve().parent
REPO_DIR = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

import mainline_engine  # noqa: E402
from mainline import contract  # noqa: E402

SECTOR_DIR = REPO_DIR / "app" / "plugins" / "sector"
BACKEND_PY = SECTOR_DIR / "backend.py"
MAINLINE_VIEW_JS = SECTOR_DIR / "frontend" / "mainline_view.js"
NODE_BIN = shutil.which("node")
WS_ROOT = REPO_DIR.parents[1]
HAS_JSDOM = bool(NODE_BIN and (WS_ROOT / "node_modules" / "jsdom").is_dir())


def _load_sector_backend():
    spec = importlib.util.spec_from_file_location("sector_backend_ml_engine_test", BACKEND_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class _FakeCtx:
    """最小只读 PluginContext：挂载真实 sector/backend.py 做端到端契约测试。"""

    def __init__(self, dbs: Dict[str, Path], panel_docs: Dict[str, Any], names: Dict[str, str] | None = None):
        self.dbs = dbs
        self.panel_docs = panel_docs
        self.jsons = {"stock_names": {"date": "2026-12-11", "names": names or {}}}

    def db_read(self, name: str) -> sqlite3.Connection:
        p = self.dbs.get(name)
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
        spec = importlib.util.spec_from_file_location(f"_ml_engine_test_lib_{name}", path)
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


def _make_demo_sector_dbs(tmp_path: Path, day: str = "2026-12-11") -> Dict[str, Path]:
    """为 `88D101.TI` 造最小可读 sqlite（用于测 sector/members/{code}?full=1 富化）。"""
    tmp_path.mkdir(parents=True, exist_ok=True)
    amv = tmp_path / "amv_board.db"
    c = sqlite3.connect(str(amv))
    c.execute("CREATE TABLE daily_total(date TEXT PRIMARY KEY, total REAL NOT NULL)")
    c.executemany("INSERT INTO daily_total VALUES(?,?)", [("2026-12-10", 1e11), (day, 1.1e11)])
    c.execute(
        "CREATE TABLE sector_meta(level TEXT, code TEXT, name TEXT, l1 TEXT, "
        "exclude INTEGER DEFAULT 0, is_unmap INTEGER DEFAULT 0, level_num INTEGER, ord INTEGER, PRIMARY KEY(level,code))"
    )
    c.execute("INSERT INTO sector_meta VALUES('L2','88D101.TI','示例行业·自动化设备','示例机械',0,0,2,0)")
    c.execute("CREATE TABLE stock_amv(date TEXT, stock TEXT, amv REAL, PRIMARY KEY(date,stock))")
    stocks = [("600901", 8e8), ("300901", 6e8), ("002901", 3e8), ("601901", 1.2e9), ("600999", 2e8)]
    for stk, val in stocks:
        c.execute("INSERT INTO stock_amv VALUES(?,?,?)", ("2026-12-10", stk, val * 0.9))
        c.execute("INSERT INTO stock_amv VALUES(?,?,?)", (day, stk, val))
    c.execute("CREATE TABLE stock_flow(date TEXT, stock_code TEXT, main_flow REAL, PRIMARY KEY(date,stock_code))")
    c.execute("INSERT INTO stock_flow VALUES(?,?,?)", (day, "600901", 2500.0))
    c.commit()
    c.close()

    ths = tmp_path / "ths_board.db"
    c2 = sqlite3.connect(str(ths))
    c2.execute("CREATE TABLE board(code TEXT PRIMARY KEY, name TEXT, sw_level INTEGER, l1 TEXT, l1_src TEXT, n_members INTEGER, updated_at TEXT)")
    c2.execute("INSERT INTO board VALUES('88D101.TI','示例行业·自动化设备',2,'示例机械','demo',5,?)", (day,))
    c2.execute("CREATE TABLE concept(code TEXT PRIMARY KEY, name TEXT, n_members INTEGER, updated_at TEXT)")
    c2.execute("CREATE TABLE broad_index(code TEXT PRIMARY KEY, name TEXT, n_members INTEGER, updated_at TEXT)")
    c2.execute("CREATE TABLE board_member(board_code TEXT, stock TEXT, PRIMARY KEY(board_code,stock))")
    c2.executemany("INSERT INTO board_member VALUES(?,?)", [("88D101.TI", s) for s, _ in stocks])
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


# ---------------------------------------------------------------- 1. --demo 契约与覆盖面
def test_demo_mixed_payload_full_contract_and_coverage(tmp_path: Path) -> None:
    out_file = tmp_path / "panel" / "amv_mainline_v3_latest.json"
    rc = mainline_engine.main(["--demo", "--date", "2026-12-11", "--out", str(out_file)])
    assert rc == 0
    assert out_file.is_file()

    doc = json.loads(out_file.read_text(encoding="utf-8"))
    assert contract.validate_v3_payload(doc) == []
    assert doc["meta"]["demo"] is True
    assert doc["meta"]["asof"] == "2026-12-11"
    assert doc["meta"]["parasite_blocked_concepts"] > 0

    # 五段周期全覆盖
    sec_stages = {s["lifecycle_stage"] for s in doc["sectors"]}
    assert {"EMERGING", "MAIN_UP", "BENIGN_PULLBACK", "CROWDED_WARN", "TRUE_BROKEN"} <= sec_stages
    th_stages = {th["lifecycle_stage"] for th in doc["macro_themes"]}
    assert {"EMERGING", "MAIN_UP", "BENIGN_PULLBACK", "CROWDED_WARN"} <= th_stages

    # 三档前端个股角色全覆盖：U40 主龙 / <40亿微盘 / 容量中军 + weak + true_cluster
    assert any(th["u40_leaders"] for th in doc["macro_themes"])
    assert any(th["micro_cap_leaders"] for th in doc["macro_themes"])
    assert any(th["core_mids"] for th in doc["macro_themes"])
    assert any(v.get("role_key") == "weak" for v in doc["stock_summary"].values())
    assert any(isinstance(v.get("true_cluster"), dict) for v in doc["stock_summary"].values())

    # 概念同源簇与映射
    assert any(cl["cluster_size"] >= 2 for cl in doc["concept_clusters"])
    assert len(doc["concept_to_cluster"]) >= 4


def test_demo_bear_scenario_empty_themes(tmp_path: Path) -> None:
    out_file = tmp_path / "bear.json"
    rc = mainline_engine.main(["--demo", "--scenario", "bear", "--date", "2026-12-11", "--out", str(out_file)])
    assert rc == 0
    doc = json.loads(out_file.read_text(encoding="utf-8"))
    assert contract.validate_v3_payload(doc) == []
    assert doc["meta"]["mkt_state3"] == "空"
    assert doc["meta"]["amv_regime"]["state"] == "空"
    assert doc["macro_themes"] == []
    assert any(s["lifecycle_stage"] == "TRUE_BROKEN" and s["grade"] == "C" for s in doc["sectors"])


# ---------------------------------------------------------------- 2. 与 sector/mainline.py 契约联调
def test_demo_feeds_sector_plugin_mainline_and_members_contract(tmp_path: Path) -> None:
    out_file = tmp_path / "amv_mainline_v3_latest.json"
    assert mainline_engine.main(["--demo", "--date", "2026-12-11", "--out", str(out_file)]) == 0
    v3_doc = json.loads(out_file.read_text(encoding="utf-8"))

    backend = _load_sector_backend()
    dbs = _make_demo_sector_dbs(tmp_path, day="2026-12-11")
    names = {
        "600901": "示例装备龙一",
        "300901": "示例传感龙二",
        "002901": "示例微盘龙01",
        "601901": "示例装备中军",
        "600999": "示例弱势股",
    }
    app = FastAPI()
    app.include_router(
        backend.register(_FakeCtx(dbs, {"amv_mainline_v3_latest": v3_doc}, names=names)),
        prefix="/api/p/sector",
    )
    client = TestClient(app)

    r_all = client.get("/api/p/sector/mainline")
    assert r_all.status_code == 200
    ml = r_all.json()
    assert ml["available"] is True
    assert ml["version"] == "v3"
    assert ml["mkt_state3"] == "转换"
    assert ml["macro_theme_count"] == 4
    assert len(ml["macro_themes"]) == 4
    assert len(ml["concept_clusters"]) == 4

    r_l2 = client.get("/api/p/sector/mainline?level=L2")
    assert r_l2.status_code == 200
    d_l2 = r_l2.json()
    assert d_l2["sectors"] and all(s["level"] == "L2" for s in d_l2["sectors"])
    assert d_l2["concept_clusters"] == []

    r_con = client.get("/api/p/sector/mainline?level=CONCEPT")
    assert r_con.status_code == 200
    d_con = r_con.json()
    assert d_con["sectors"] and all(s["level"] == "CONCEPT" for s in d_con["sectors"])
    assert len(d_con["concept_clusters"]) == 4

    r_v3 = client.get("/api/p/sector/mainline_v3")
    assert r_v3.status_code == 200 and r_v3.json()["version"] == "v3"

    r_mem = client.get("/api/p/sector/members/88D101.TI?full=1&period=3")
    assert r_mem.status_code == 200
    mem = r_mem.json()
    assert mem["sector_mainline"]["grade"] == "S"
    assert mem["sector_mainline"]["lifecycle_stage"] == "MAIN_UP"
    assert mem["sector_mainline"]["macro_theme_name"] == "示例赛道·智能装备"
    by_stk = {row["stock_code"]: row for row in mem["rows"]}
    assert by_stk["600901"]["role"]["key"] == "leader"
    assert by_stk["600901"]["role"]["is_micro_cap"] is False
    assert by_stk["600901"]["true_cluster"]["is_implicit"] is True
    assert by_stk["002901"]["role"]["key"] == "leader"
    assert by_stk["002901"]["role"]["is_micro_cap"] is True
    assert by_stk["601901"]["role"]["key"] == "core"
    assert by_stk["600999"]["role"]["key"] == "weak"


# ---------------------------------------------------------------- 3. 与前端 mainline_v3.js 实渲染验收
@pytest.mark.skipif(not HAS_JSDOM, reason="需要 node 与工作区根 jsdom")
def test_demo_renders_cleanly_in_frontend_mainline_v3_js(tmp_path: Path) -> None:
    mixed_file = tmp_path / "mixed.json"
    bear_file = tmp_path / "bear.json"
    assert mainline_engine.main(["--demo", "--date", "2026-12-11", "--out", str(mixed_file)]) == 0
    assert mainline_engine.main(["--demo", "--scenario", "bear", "--date", "2026-12-11", "--out", str(bear_file)]) == 0

    backend = _load_sector_backend()
    ml_mixed = backend._mainline.build_mainline(_FakeCtx({}, {"amv_mainline_v3_latest": json.loads(mixed_file.read_text(encoding="utf-8"))}))
    ml_bear = backend._mainline.build_mainline(_FakeCtx({}, {"amv_mainline_v3_latest": json.loads(bear_file.read_text(encoding="utf-8"))}))

    js_script = """
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const payload = JSON.parse(fs.readFileSync(0, 'utf8'));
const require = createRequire(path.join(payload.wsRoot, 'package.json'));
const { JSDOM } = require('jsdom');

const dom = new JSDOM('<!doctype html><html><head></head><body></body></html>');
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.Node = dom.window.Node;
globalThis.HTMLElement = dom.window.HTMLElement;

const ML = await import(pathToFileURL(payload.mainlineViewJs).href);
ML.ensureMlCss(document);

function makeCtx(ml) {
  const c = {
    mainline: ml,
    mlFilter: 'active',
    mlScope: 'ALL',
    mlSort: 'score',
    mlQuery: '',
    _opened: [],
    _openDetail(code, name, lv) { c._opened.push({ code, name, lv }); },
    _paintControls() {},
    _loadAll() {},
    _render() {
      document.body.textContent = '';
      document.body.append(ML.renderMainlineView(c));
    },
  };
  return c;
}

const c1 = makeCtx(payload.mixed);
c1._render();
assert.equal(c1.mlFilter, 'themes');
const cards = document.querySelectorAll('.ml-th-card');
assert.equal(cards.length, 4);
const txt = document.body.textContent;
for (const token of ['起势萌芽', '主升发酵', '良性回调', '高位拥挤预警', 'U40 主龙', '<40亿微盘', '容量中军']) {
  assert.ok(txt.includes(token), 'missing UI token: ' + token);
}
assert.ok(document.querySelector('.ml-cw-inline.is-warn'));
assert.ok(document.querySelector('.role-badge.role-micro'));
assert.ok(document.querySelector('.ml-para-stat'));

// 展开抽屉并点击子板块 chip
const drawerBtn = cards[0].querySelector('[data-theme-drawer-toggle]');
const drawer = cards[0].querySelector('.ml-th-drawer');
assert.equal(drawer.hidden, true);
drawerBtn.click();
assert.equal(drawer.hidden, false);
cards[0].querySelector('[data-open-sector]').click();
assert.equal(c1._opened.length, 1);

// 依次切换全部 KPI 过滤标签
for (const cls of ['.ml-kpi.k-accel', '.ml-kpi.k-pullback', '.ml-kpi.k-crowded', '.ml-kpi.k-broken']) {
  const btn = document.querySelector(cls);
  assert.ok(btn, 'missing kpi: ' + cls);
  btn.click();
  assert.ok(document.querySelectorAll('.ml-item').length >= 1, 'empty items for ' + cls);
}

// 空头防御日
const c2 = makeCtx(payload.bear);
c2._render();
const bearEmpty = document.querySelector('.ml-bear-empty');
assert.ok(bearEmpty && bearEmpty.textContent.includes('空头防御日'));
process.stdout.write('OK');
""".strip()

    proc = subprocess.run(
        [NODE_BIN, "--input-type=module", "-e", js_script],
        input=json.dumps({
            "wsRoot": str(WS_ROOT),
            "mainlineViewJs": str(MAINLINE_VIEW_JS),
            "mixed": ml_mixed,
            "bear": ml_bear,
        }),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    assert proc.returncode == 0, f"JS render test failed: {proc.stderr}"
    assert proc.stdout.strip() == "OK"


# ---------------------------------------------------------------- 4. --data-dir 开源降级模式
def _seed_open_source_data_dir(data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    days = [f"2026-12-{i:02d}" for i in range(1, 22)]

    # amv_board.db
    c = sqlite3.connect(str(data_dir / "amv_board.db"))
    c.execute("CREATE TABLE daily_total(date TEXT PRIMARY KEY, total REAL NOT NULL)")
    c.executemany("INSERT INTO daily_total VALUES(?,?)", [(d, 1e11 * (1.0 + 0.002 * i)) for i, d in enumerate(days)])
    c.execute(
        "CREATE TABLE sector_meta(level TEXT, code TEXT, name TEXT, l1 TEXT, "
        "exclude INTEGER DEFAULT 0, is_unmap INTEGER DEFAULT 0)"
    )
    c.executemany(
        "INSERT INTO sector_meta VALUES(?,?,?,?,0,0)",
        [
            ("L2", "881001.TI", "测试电子", "电子"),
            ("L2", "881002.TI", "测试煤炭", "煤炭"),
            ("L3", "884001.TI", "测试芯片", "电子"),
            ("CONCEPT", "885001.TI", "测试概念甲", "题材"),
            ("CONCEPT", "885002.TI", "测试概念乙", "题材"),
        ],
    )
    c.execute(
        "CREATE TABLE sector_daily(date TEXT, level TEXT, code TEXT, name TEXT, "
        "amv REAL, share REAL, rank INTEGER, d1 REAL, d5 REAL, d20 REAL)"
    )
    sd_rows = []
    for i, d in enumerate(days):
        sh1 = 0.05 + 0.001 * i
        sh2 = 0.05 - 0.001 * i
        sd_rows.extend([
            (d, "L2", "881001.TI", "测试电子", sh1 * 1e11, sh1, 1, 0.001, 0.005 if i >= 5 else None, None),
            (d, "L2", "881002.TI", "测试煤炭", sh2 * 1e11, sh2, 2, -0.001, -0.005 if i >= 5 else None, None),
            (d, "L3", "884001.TI", "测试芯片", 0.03 * 1e11, 0.03, 1, 0.0005, 0.003 if i >= 5 else None, None),
            (d, "CONCEPT", "885001.TI", "测试概念甲", 0.04 * 1e11, 0.04, 1, 0.001, 0.004 if i >= 5 else None, None),
            (d, "CONCEPT", "885002.TI", "测试概念乙", 0.038 * 1e11, 0.038, 2, 0.0008, 0.003 if i >= 5 else None, None),
        ])
    c.executemany("INSERT INTO sector_daily VALUES(?,?,?,?,?,?,?,?,?,?)", sd_rows)
    c.execute("CREATE TABLE stock_amv(date TEXT, stock TEXT, amv REAL)")
    for d in days[-6:]:
        for s, a in [("600101", 8e8), ("002101", 2e8), ("601101", 1.5e9), ("600201", 4e8)]:
            c.execute("INSERT INTO stock_amv VALUES(?,?,?)", (d, s, a))
    c.commit()
    c.close()

    # ths_board.db
    c2 = sqlite3.connect(str(data_dir / "ths_board.db"))
    c2.execute("CREATE TABLE board(code TEXT PRIMARY KEY, name TEXT, sw_level INTEGER, l1 TEXT)")
    c2.executemany("INSERT INTO board VALUES(?,?,?,?)", [
        ("881001.TI", "测试电子", 2, "电子"),
        ("881002.TI", "测试煤炭", 2, "煤炭"),
        ("884001.TI", "测试芯片", 3, "电子"),
    ])
    c2.execute("CREATE TABLE board_member(board_code TEXT, stock TEXT)")
    c2.executemany("INSERT INTO board_member VALUES(?,?)", [
        ("881001.TI", "600101"), ("881001.TI", "002101"), ("881001.TI", "601101"),
        ("884001.TI", "600101"), ("884001.TI", "601101"),
        ("881002.TI", "600201"),
    ])
    c2.execute("CREATE TABLE concept(code TEXT PRIMARY KEY, name TEXT)")
    c2.executemany("INSERT INTO concept VALUES(?,?)", [("885001.TI", "测试概念甲"), ("885002.TI", "测试概念乙")])
    c2.execute("CREATE TABLE concept_member(concept_code TEXT, stock TEXT)")
    c2.executemany("INSERT INTO concept_member VALUES(?,?)", [
        ("885001.TI", "600101"), ("885001.TI", "002101"), ("885001.TI", "601101"),
        ("885002.TI", "600101"), ("885002.TI", "002101"), ("885002.TI", "601101"),
    ])
    c2.commit()
    c2.close()

    # ths_index.db
    c3 = sqlite3.connect(str(data_dir / "ths_index.db"))
    c3.execute("CREATE TABLE index_daily(date TEXT, code TEXT, c REAL)")
    for i, d in enumerate(days):
        c3.executemany("INSERT INTO index_daily VALUES(?,?,?)", [
            (d, "000300.SH", 3800.0 + i * 2.0),
            (d, "881001.TI", 1000.0 + i * 8.0),
            (d, "881002.TI", 1000.0 - i * 6.0),
            (d, "884001.TI", 1000.0 + i * 7.0),
            (d, "885001.TI", 1000.0 + i * 9.0),
            (d, "885002.TI", 1000.0 + i * 6.0),
        ])
    c3.commit()
    c3.close()

    # track_pool.db (仅普通 OHLCV)
    c4 = sqlite3.connect(str(data_dir / "track_pool.db"))
    c4.execute("CREATE TABLE kline(ts_code TEXT, trade_date TEXT, close REAL, amount REAL, pct_chg REAL)")
    c4.execute("CREATE TABLE factor(ts_code TEXT, trade_date TEXT, qfq_scale REAL, qfq_offset REAL)")
    c4.execute("CREATE TABLE float_anchor(ts_code TEXT PRIMARY KEY, float_shares REAL)")
    c4.execute("CREATE TABLE pool(ts_code TEXT PRIMARY KEY, name TEXT)")
    c4.executemany("INSERT INTO pool VALUES(?,?)", [
        ("600101.SH", "测试龙一"), ("002101.SZ", "测试微盘"), ("601101.SH", "测试中军"), ("600201.SH", "测试弱股"),
    ])
    c4.executemany("INSERT INTO float_anchor VALUES(?,?)", [
        ("600101.SH", 8e8),   # 约 80亿+ -> U40
        ("002101.SZ", 1e8),   # 约 10亿 -> <40亿微盘
        ("601101.SH", 3e9),   # 大容量中军
        ("600201.SH", 5e8),
    ])
    for i, d in enumerate(days):
        d8 = d.replace("-", "")
        p_up = 10.0 * (1.02 ** i)
        p_mic = 10.0 * (1.03 ** i)
        p_mid = 20.0 * (1.01 ** i)
        p_dn = 12.0 * (0.985 ** i)
        for ts, cl, pct in [
            ("600101.SH", p_up, 10.0 if i >= len(days) - 2 else 2.0),
            ("002101.SZ", p_mic, 10.0 if i == len(days) - 1 else 3.0),
            ("601101.SH", p_mid, 1.0),
            ("600201.SH", p_dn, -1.5),
        ]:
            c4.execute("INSERT INTO kline VALUES(?,?,?,?,?)", (ts, d8, cl, 1e8, pct))
            c4.execute("INSERT INTO factor VALUES(?,?,1.0,0.0)", (ts, d8))
    c4.commit()
    c4.close()


def test_degraded_data_dir_mode_open_source_pipeline(tmp_path: Path) -> None:
    data_dir = tmp_path / "open_data"
    _seed_open_source_data_dir(data_dir)
    out_file = tmp_path / "out" / "amv_mainline_v3_latest.json"

    rc = mainline_engine.main(["--data-dir", str(data_dir), "--out", str(out_file)])
    assert rc == 0
    doc = json.loads(out_file.read_text(encoding="utf-8"))
    assert contract.validate_v3_payload(doc) == []
    assert doc["meta"]["demo"] is False
    assert doc["meta"]["mode"] == "degraded"
    assert doc["meta"]["asof"] == "2026-12-21"
    assert "开源通用降级口径" in doc["meta"]["caliber"]
    assert doc["by_code"]["881002.TI"]["grade"] == "C"
    assert doc["by_code"]["881002.TI"]["badge_key"] == "broken"
    assert len(doc["concept_clusters"]) == 1
    assert doc["concept_clusters"][0]["cluster_size"] == 2
    assert any(th["micro_cap_leaders"] for th in doc["macro_themes"])
    assert any(th["u40_leaders"] for th in doc["macro_themes"])

    # 可直接被 sector/mainline.py 消费
    backend = _load_sector_backend()
    res = backend._mainline.build_mainline(_FakeCtx({}, {"amv_mainline_v3_latest": doc}))
    assert res["available"] is True and res["version"] == "v3"


def test_degraded_minimal_and_missing_data_dir(tmp_path: Path) -> None:
    # 缺失目录返回 exit=2
    assert mainline_engine.main(["--data-dir", str(tmp_path / "nope")]) == 2

    # 仅最小 amv_board.db + ths_board.db（缺 track_pool / ths_index）也可降级出合法契约 JSON
    min_dir = tmp_path / "minimal"
    dbs = _make_demo_sector_dbs(min_dir)
    assert dbs["amv_board.db"].is_file()
    out_file = tmp_path / "minimal_out.json"
    rc = mainline_engine.main(["--data-dir", str(min_dir), "--out", str(out_file)])
    assert rc == 0
    doc = json.loads(out_file.read_text(encoding="utf-8"))
    assert contract.validate_v3_payload(doc) == []
    assert any("track_pool.db" in w for w in doc["meta"]["warnings"])


# ---------------------------------------------------------------- 5. 写盘安全护栏与 dry-run
def test_safety_guards_block_prod_panel_and_repo_writes(tmp_path: Path) -> None:
    prod_v2 = contract.PROD_PANEL_DIR / "amv_mainline_latest.json"
    prod_v3 = contract.PROD_PANEL_DIR / "amv_mainline_v3_latest.json"
    for bad_target in (
        prod_v2,
        prod_v3,
        contract.PROD_PANEL_DIR,
        tmp_path / "amv_mainline_latest.json",
        contract.REPO_DIR / "tools" / "should_not_write.json",
    ):
        before = prod_v3.read_bytes() if prod_v3.is_file() else None
        rc = mainline_engine.main(["--demo", "--out", str(bad_target)])
        assert rc == 3, f"护栏未拦截：{bad_target}"
        if before is not None:
            assert prod_v3.read_bytes() == before

    dry_target = tmp_path / "dry_only.json"
    assert mainline_engine.main(["--demo", "--dry-run", "--out", str(dry_target)]) == 0
    assert not dry_target.exists()


# ---------------------------------------------------------------- 6. 脱敏与纯标准库依赖守门
def test_open_source_sanitization_and_stdlib_only() -> None:
    prod_targets = [TOOLS_DIR / "mainline_engine.py", *sorted((TOOLS_DIR / "mainline").glob("*.py"))]
    all_targets = [*prod_targets, TOOLS_DIR / "test_mainline_engine.py"]
    forbidden_mods = {"track_data", "numpy", "pandas", "scipy", "sklearn", "eltdx", "xtquant", "requests"}
    path_pat = re.compile(r"[A-Za-z]:[\\/]+U" + r"sers[\\/]+|(?:/U" + r"sers/|/h" + r"ome/)", re.I)
    home_user = Path.home().name
    skip_users = {"runner", "runneradmin", "user", "root", "ubuntu", "administrator"}
    check_user = bool(home_user and len(home_user) >= 4 and home_user.lower() not in skip_users)
    user_pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(home_user)}(?![A-Za-z0-9_])") if check_user else None

    for p in all_targets:
        text = p.read_text(encoding="utf-8-sig")
        assert not path_pat.search(text), f"发现未脱敏系统路径：{p}"
        if user_pat is not None:
            assert not user_pat.search(text), f"发现当前系统用户名：{p}"

    priv_pat = re.compile(r"amv_mainline_v3\.py|postclose_chain", re.I)
    for p in prod_targets:
        text = p.read_text(encoding="utf-8-sig")
        assert not priv_pat.search(text), f"发现私有调度/脚本名引用：{p}"
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in forbidden_mods, f"{p.name} 禁止导入 {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                assert top not in forbidden_mods, f"{p.name} 禁止导入 {node.module}"
