# -*- coding: utf-8 -*-
"""K 线右侧「概览」增强端点（`app/plugins/kline/overview.py`）契约、TTM 分红去重、解禁排雷与回放防未来单测。"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import paths as core_paths  # noqa: E402
from app.core import sim_clock as sc  # noqa: E402
from app.core.contract import PluginContext, load_manifest, scan_plugin_source  # noqa: E402
from app.plugins.kline import backend as K_BE  # noqa: E402
from app.plugins.kline import chips_meta as K_CM  # noqa: E402
from app.plugins.kline import overview as K_OV  # noqa: E402

KLINE_DIR = ROOT / "app" / "plugins" / "kline"


class _Table:
    def __init__(self, rows):
        self.rows = tuple(rows)


class _Resp:
    def __init__(self, tables):
        self.result_sets = tuple(_Table(t) for t in tables)

    @property
    def rows(self):
        return self.result_sets[0].rows if self.result_sets else ()


class _FakeOverviewF10:
    def __init__(self, fail=()):
        self.calls = []
        self.fail = set(fail)

    def _hit(self, tag, *args):
        self.calls.append((tag, *args))
        if tag in self.fail:
            raise RuntimeError(f"upstream fail: {tag}")

    def digest(self, code, section="profile", **kw):
        self._hit("digest", code, section)
        return _Resp([
            [{"gsdw": "高尔夫服饰领军企业", "jqjzcsyl": 13.47, "jjrq": None, "kfjlr": 734823855.64}],
            [{"T017": "高端服饰研发设计与品牌运营", "hy1": "纺织服饰", "hy2": "服装家纺"}],
            [],
            [],
            [{"bgq": "2026-09-30", "kfjlrtbzzl": 27.15, "yysrtbzzl": 27.36, "gmjlrtbzzl": 20.51, "mll": 75.03, "zcfzl": 30.72, "mgjjxjl": 1.61}],
            [],
            [{"sylttm": 27.06, "sjl": 3.24, "zgb": 570707084, "ltag": 386937418}],
            [],
            [{"pjgdsyll": 19.18}],
        ])

    def company_profile(self, code, section="0", **kw):
        self._hit("company_profile", code, section)
        return _Resp([
            [{"T038": "广东省-广州市", "bkzs": "中证1000,国证2000", "glxx": "谢秉政", "T017": "高端服饰研发设计与品牌运营"}],
            [{"N002": "上装类", "N004": 0.5646}, {"N002": "其他（补充）", "N004": 0.99}],
        ])

    def shareholders(self, code, section="institutions", **kw):
        self._hit(f"shareholders:{section}", code)
        if section == "institutions":
            return _Resp([[
                {"T002": "2026-09-30", "T003": 81, "T004": -12, "T008": 27.05, "T010": -1.8},
                {"T002": "2026-06-30", "T003": 93, "T004": 15, "T008": 28.85, "T010": 2.1},
            ]])
        # top_circulating: include BOTH 2026-09-30 and older 2026-06-30 with isbgq=1 to verify no cross-period inflation
        return _Resp([
            [],
            [
                {"rq": "2026-09-30", "gd": "全国社保基金一一零组合", "lb": "社保", "isbgq": 1},
                {"rq": "2026-09-30", "gd": "富国消费精选基金", "lb": "基金", "isbgq": 1},
                {"rq": "2026-09-30", "gd": "易方达品质动能基金", "lb": "基金", "isbgq": 1},
                {"rq": "2026-06-30", "gd": "旧季度基金A", "lb": "基金", "isbgq": 1},
                {"rq": "2026-06-30", "gd": "旧季度QFII", "lb": "QFII", "isbgq": 1},
            ],
        ])

    def capital_structure(self, code, section="restricted", **kw):
        self._hit("capital_structure", code, section)
        # T010 is total shares (e.g. A+H = 100000.0 wan), while A-share float_shares from digest is 386937418 (38693.74 wan)
        return _Resp([[
            {"T003": 20220115, "T004": 1800.0, "T010": 100000.0, "T006": "首发限售", "T012": "实施"},
            {"T003": 20270120, "T004": 3100.0, "T010": 100000.0, "T006": "定向增发", "T012": "预估"},
            {"T003": 20280620, "T004": 5000.0, "T010": 100000.0, "T006": "远期解禁", "T012": "预估"},
        ]])

    def dividend_financing(self, code, section="fh", **kw):
        self._hit("dividend_financing", code, section)
        # Include: future proposal (excluded from TTM), short "10派256.00元", special interim, and prior-year Q3 (deduped)
        return _Resp([[
            {"rq": "2026-12-31", "T003": "2027-01-05", "T021": "2027-01-15", "T036": "董事会预案", "T004": "10派999.00元(含税)"},
            {"rq": "2026-09-30", "T003": "2026-11-28", "T021": "2026-12-17", "T036": "实施方案", "T004": "10派256.00元（含税）"},
            {"rq": "2026-08-15", "T003": "2026-08-20", "T021": "2026-09-01", "T036": "实施方案", "T004": "每10股派10.00元(含税)"},
            {"rq": "2026-06-30", "T003": "2026-08-15", "T021": None, "T036": "董事会预案", "T004": "不分配不转增"},
            {"rq": "2025-12-31", "T003": "2026-04-17", "T021": "2026-06-25", "T036": "实施方案", "T004": "每10股派280.00元(含税)"},
            {"rq": "2025-09-30", "T003": "2025-12-20", "T021": "2025-12-28", "T036": "实施方案", "T004": "每10股派240.00元(含税)"},
        ]])


@pytest.fixture(autouse=True)
def _clean_caches():
    K_OV.reset()
    K_CM._TL_MEMO.clear()
    yield
    K_OV.reset()
    K_CM._TL_MEMO.clear()


def _make_live_ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: _FakeOverviewF10 | None, *, today8: str = "20261225"):
    monkeypatch.setattr(core_paths, "OUT_DIR", tmp_path / "out")
    real_ctx = PluginContext(load_manifest(KLINE_DIR))

    def _f10_call(fn_name: str, *args, **kwargs):
        if fake is None:
            raise RuntimeError("F10Client unavailable")
        return getattr(fake, fn_name)(*args, **kwargs)

    def _norm(code: str) -> str:
        s = str(code or "").strip().upper()
        if "." in s and len(s) == 9:
            b, suf = s.split(".")
            if b.isdigit() and suf in ("SH", "SZ", "BJ"):
                return suf.lower() + b
        return ""

    def _empty_db(_name: str):
        return sqlite3.connect(":memory:")

    quotes = SimpleNamespace(
        normalize=_norm,
        free_float=lambda glb: 311597800.0 if glb == "sz002832" else None,
        f10_no_proxy=None,
        f10_call=_f10_call,
    )
    clock = SimpleNamespace(expected_data_date8=lambda: today8)
    return SimpleNamespace(
        id=real_ctx.id,
        manifest=real_ctx.manifest,
        cache_read=real_ctx.cache_read,
        cache_write=real_ctx.cache_write,
        db_read=_empty_db,
        quotes=quotes,
        trade_clock=clock,
        sim=SimpleNamespace(is_replay=lambda: False),
    )


def test_overview_extracts_all_layers_and_dedups_ttm_dividends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeOverviewF10()
    ctx = _make_live_ctx(tmp_path, monkeypatch, fake, today8="20261225")
    out = K_OV.build_overview(ctx, "002832.SZ")

    assert out["ok"] is True and out["errors"] == []
    assert out["sim_replay"] is False and out["sim_sealed"] is False
    assert out["region"] == "广东·广州"
    assert out["positioning"] == "高尔夫服饰领军企业"
    assert out["top_product"] == "上装类(56%)"
    assert out["broad_indices"] == ["中证1000", "国证2000"]
    assert out["free_float"] == 311597800.0
    assert out["float_shares"] == 386937418.0
    assert out["report_date"] == "2026-09-30"
    assert out["roe"] == pytest.approx(13.47)
    assert out["deduct_yoy"] == pytest.approx(27.15)
    assert out["rev_yoy"] == pytest.approx(27.36)
    assert out["gross_margin"] == pytest.approx(75.03)
    assert out["debt_ratio"] == pytest.approx(30.72)
    assert out["ocf_ps"] == pytest.approx(1.61)

    # TTM dividend must sum 2026Q3 (25.6) + special 2026-08-15 (1.0) + 2025Q4 (28.0) = 54.6 (excluding future 99.9 & deduping 2025Q3 24.0)
    assert out["div_ps_ttm"] == pytest.approx(54.6, abs=1e-4)

    # Smart tags must only reflect latest period 2026-09-30 (no stale 2026-06-30 QFII or 3rd fund)
    assert out["smart_tags"] == ["社保养老", "公募×2"]
    assert out["inst"] == {"date": "2026-09-30", "count": 81, "count_chg": -12, "float_pct": 27.05, "pct_chg": -1.8}

    # Upcoming unlock within 90d: 3100.0 wan / 38693.7418 wan A-share float = 8.01% (NOT 3.1% against 100000 wan total shares!)
    assert out["next_unlock"]["date"] == "2027-01-20"
    assert out["next_unlock"]["days"] == 26
    assert out["next_unlock"]["pct_basis"] == "float"
    assert out["next_unlock"]["float_pct"] == pytest.approx(8.01, abs=0.02)

    # Disk & memory cache reuse (zero new upstream calls)
    n_calls = len(fake.calls)
    K_OV.reset()
    cached = K_OV.build_overview(ctx, "002832.SZ")
    assert len(fake.calls) == n_calls
    assert cached["positioning"] == "高尔夫服饰领军企业"


def test_overview_partial_degradation_and_route_wiring(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeOverviewF10(fail={"capital_structure", "dividend_financing"})
    ctx = _make_live_ctx(tmp_path, monkeypatch, fake)

    app = FastAPI()
    app.include_router(K_BE.register(ctx), prefix="/api/p/kline")
    cli = TestClient(app)

    res = cli.get("/api/p/kline/overview/002832.SZ")
    assert res.status_code == 200
    body = res.json()
    assert body["region"] == "广东·广州"
    assert body["roe"] == pytest.approx(13.47)
    assert set(body["errors"]) == {"restricted", "dividend"}
    assert body["next_unlock"] is None and body["div_ps_ttm"] is None


def test_overview_replay_mode_seals_live_f10_and_enforces_pit_veil(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeOverviewF10()
    ctx = _make_live_ctx(tmp_path, monkeypatch, fake)
    sim_ctx = sc.SimContext(
        mode="replay",
        session_id="pit_ov_test",
        as_of_date="20260420",
        as_of_time="10:30:00",
        daily_watermark="20260420",
        stream_ts=sc._compute_stream_ts("20260420", "10:30:00"),
    )

    def _veiled_db(db_name: str):
        conn = sqlite3.connect(":memory:")
        if db_name == "amv_board.db":
            conn.execute("CREATE TABLE stock_state (date TEXT, stock TEXT, sh REAL)")
            conn.execute("INSERT INTO stock_state VALUES ('2026-04-15', '002832', 350000000.0)")
            conn.execute("INSERT INTO stock_state VALUES ('2026-09-30', '002832', 999999999.0)")
        elif db_name == "track_pool.db":
            conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, close REAL)")
            conn.execute("INSERT INTO kline VALUES ('002832.SZ', '20260420', 22.0)")
            conn.execute("INSERT INTO kline VALUES ('002832.SZ', '20260425', 88.0)")
            conn.execute("CREATE TABLE float_shares_events (ts_code TEXT, eff_date TEXT, prev_float REAL, float_shares REAL)")
            conn.execute("CREATE TABLE corp_action (ts_code TEXT, event_date INTEGER, m REAL, c REAL)")
            conn.execute(
                "CREATE TABLE fundamental (ts_code TEXT, report_date TEXT, announce_time TEXT, "
                "roe REAL, rev_growth REAL, gross_margin REAL, net_growth REAL, ocf REAL)"
            )
            # 2025 annual report announced BEFORE 20260420 -> visible
            conn.execute(
                "INSERT INTO fundamental VALUES ('002832.SZ', '20251231', '20260410', 16.5, 12.3, 74.2, 15.8, 820000000.0)"
            )
            # 2026 Q1 report announced AFTER 20260420 (on 20260428) -> MUST BE VEILED!
            conn.execute(
                "INSERT INTO fundamental VALUES ('002832.SZ', '20260331', '20260428', 99.9, 99.9, 99.9, 99.9, -999999.0)"
            )
            conn.execute(
                "CREATE TABLE fundamental_extra (ts_code TEXT, trade_date TEXT, static_pe_ttm REAL, div_yield REAL, free_ltgb REAL)"
            )
            conn.execute("INSERT INTO fundamental_extra VALUES ('002832.SZ', '20260420', 18.4, 3.15, 28000.0)")
            conn.execute("INSERT INTO fundamental_extra VALUES ('002832.SZ', '20260425', 88.8, 9.99, 99999.0)")
        elif db_name == "ths_board.db":
            conn.execute("CREATE TABLE broad_index (code TEXT)")
        sc.apply_sqlite_time_veil(conn, db_name, sim_ctx)
        return conn

    free_float_called = []
    ctx.db_read = _veiled_db
    ctx.quotes.free_float = lambda glb: (free_float_called.append(glb), 999999.0)[1]
    ctx.sim = SimpleNamespace(
        is_replay=lambda: True,
        current=lambda: sim_ctx,
        effective_now=lambda: datetime(2026, 4, 20, 10, 30, 0),
        cache_scope=lambda g="stream": f"replay:{g}:20260420",
    )

    out = K_OV.build_overview(ctx, "002832.SZ")
    assert out["sim_replay"] is True and out["sim_sealed"] is True
    assert fake.calls == [], "Replay mode must NEVER call live F10Client!"
    assert free_float_called == [], "Replay mode must NEVER call live socket free_float!"

    # Must reflect 2025-12-31 report (announced 2026-04-10), ZERO leak of 2026-03-31 report (announced 2026-04-28)
    assert out["report_date"] == "2025-12-31"
    assert out["announce_date"] == "2026-04-10"
    assert out["roe"] == pytest.approx(16.5)
    assert out["rev_yoy"] == pytest.approx(12.3)
    assert out["net_yoy"] == pytest.approx(15.8)
    assert out["float_shares"] == pytest.approx(350000000.0)
    assert out["float_mcap_pit"] == pytest.approx(22.0 * 350000000.0)
    assert out["pe_ttm_fb"] == pytest.approx(18.4)
    assert out["div_yield_pit"] == pytest.approx(3.15)
    assert out["free_float"] == pytest.approx(280000000.0)
    assert out["region"] is None and out["positioning"] is None and out["next_unlock"] is None


def test_kline_overview_passes_arch_guard() -> None:
    src = (KLINE_DIR / "overview.py").read_text(encoding="utf-8")
    hits = scan_plugin_source(src, "app/plugins/kline/overview.py", "kline", set(), {"kline"})
    assert hits == set(), f"kline/overview.py 存在架构违规: {hits}"
