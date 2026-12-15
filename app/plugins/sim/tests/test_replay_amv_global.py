# -*- coding: utf-8 -*-
"""回放态 0AMV 因果合成（replay_amv.py）+ AMV 研究/日线水线隔离单测（全 mock、零实盘写入）。"""
from __future__ import annotations

import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.plugins.amv import backend as amv_backend  # noqa: E402
from app.plugins.amv import research as amv_research  # noqa: E402
from app.plugins.sim import replay_amv  # noqa: E402


@dataclass
class _FakeSimCtx:
    mode: str = "replay"
    session_id: str = "u_test"
    as_of_date: str = "20261210"
    as_of_time: str = "10:00:00"
    daily_watermark: str = "20261209"
    reveal: bool = False


def _make_amv_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "amv_board.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE daily_total (date TEXT, total REAL);
        CREATE TABLE sector_daily (date TEXT, level TEXT, code TEXT, name TEXT, amv REAL, share REAL, rank INT, d1 REAL, d5 REAL, d20 REAL);
        CREATE TABLE stock_top (date TEXT, sector_code TEXT, stock_code TEXT, stock_name TEXT, amt REAL, contrib REAL, rank INT);
        CREATE TABLE stock_amv (date TEXT, stock TEXT, amv REAL);
        CREATE TABLE stock_state (stock TEXT, date TEXT, alive REAL, sh REAL);
    """)
    # T-2 (2026-12-08), T-1 (2026-12-09), 以及未来日 T+0 (2026-12-10) & T+1 (2026-12-11) 用于防泄露检验
    conn.executemany("INSERT INTO daily_total VALUES (?, ?)", [
        ("2026-12-07", 950.0),
        ("2026-12-08", 980.0),
        ("2026-12-09", 1000.0),
        ("2026-12-10", 9999.0),
        ("2026-12-11", 8888.0),
    ])
    conn.executemany("INSERT INTO sector_daily VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, 0)", [
        ("2026-12-09", "L2", "881101.TI", "半导体", 600.0, 0.6, 1),
        ("2026-12-09", "L2", "881102.TI", "医药", 400.0, 0.4, 2),
        # 未来日故意写极端值，绝不能被 T-1 基线读到
        ("2026-12-10", "L2", "881101.TI", "半导体", 99999.0, 0.99, 1),
    ])
    conn.executemany("INSERT INTO stock_top VALUES (?, ?, ?, ?, ?, ?, ?)", [
        ("2026-12-09", "881101.TI", "688256", "寒武纪", 400.0, 0.4, 1),
        ("2026-12-09", "881101.TI", "300308", "中际旭创", 200.0, 0.2, 2),
        ("2026-12-09", "881102.TI", "600276", "恒瑞医药", 400.0, 0.4, 1),
    ])
    for dt_s, mult in (("2026-12-07", 0.95), ("2026-12-08", 0.98), ("2026-12-09", 1.0), ("2026-12-10", 9.9)):
        conn.executemany("INSERT INTO stock_amv VALUES (?, ?, ?)", [
            (dt_s, "688256", 400.0 * mult),
            (dt_s, "300308", 200.0 * mult),
            (dt_s, "600276", 400.0 * mult),
        ])
        conn.executemany("INSERT INTO stock_state VALUES (?, ?, ?, ?)", [
            ("688256", dt_s, 100.0, 1000.0),
            ("300308", dt_s, 50.0, 500.0),
            ("600276", dt_s, 100.0, 1000.0),
        ])
    conn.commit()
    conn.close()
    return db_path


class _FakeMD:
    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self.ctx = self

    def db_read(self, name: str) -> sqlite3.Connection:
        assert name == "amv_board.db"
        return sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)

    def get_intraday_bars(self, ts_code: str, d8: str, *, as_of_time: Any = None, freq: str = "auto", session_id: str = "default") -> dict[str, Any]:
        # 09:35 -> +1% (688256), +0% (300308), -1% (600276)
        # 10:00 -> +3% (688256), +1.5% (300308), -2% (600276)
        # 14:30 -> +9% (688256), +8% (300308), -5% (600276)  (未来时点，10:00 绝不能泄露!)
        series = {
            "688256.SH": (100.0, [("09:35", 101.0, 1e8), ("10:00", 103.0, 2e8), ("14:30", 109.0, 5e8)]),
            "300308.SZ": (100.0, [("09:35", 100.0, 5e7), ("10:00", 101.5, 1e8), ("14:30", 108.0, 3e8)]),
            "600276.SH": (100.0, [("09:35", 99.0, 1e8), ("10:00", 98.0, 1e8), ("14:30", 95.0, 2e8)]),
            "880008.SH": (1000.0, [("09:35", 1002.0, 1e9), ("10:00", 1005.0, 2e9), ("14:30", 1040.0, 5e9)]),
            "000001.SH": (3000.0, [("09:35", 3006.0, 1e9), ("10:00", 3015.0, 2e9), ("14:30", 3090.0, 5e9)]),
        }
        if ts_code not in series:
            return {"ts_code": ts_code, "trade_date": d8, "freq": "none", "bars": []}
        pre, pts = series[ts_code]
        return {
            "ts_code": ts_code,
            "trade_date": d8,
            "freq": "5m",
            "prev_close": pre,
            "bars": [{"t": f"{d8[:4]}-{d8[4:6]}-{d8[6:8]} {hm}:00", "open": c, "close": c, "amount": amt} for hm, c, amt in pts],
        }

    def get_daily_bars(self, ts_code: str, date8: str, limit: int = 3, adjust: str = "raw") -> list[dict[str, Any]]:
        return []


def test_replay_amv_real_snapshot_truncation(tmp_path: Path) -> None:
    """当日存在真实 amv_live_sector_track 快照时，严格按 cutoff_ts 截断，不触发合成。"""
    replay_amv.clear_cache()
    md = _FakeMD(_make_amv_db(tmp_path))
    raw_doc = {
        "meta": {"source": "prod_feed"},
        "dates": {
            "20261209": [{"ts": "2026-12-09 15:00:00", "all": 0.5, "boards": {}}],
            "20261210": [
                {"ts": "2026-12-10 09:35:00", "all": 0.2, "boards": {"881101.TI": {"name": "半导体", "amv_pct": 0.6}}},
                {"ts": "2026-12-10 10:00:00", "all": 0.4, "boards": {"881101.TI": {"name": "半导体", "amv_pct": 1.2}}},
                {"ts": "2026-12-10 14:30:00", "all": 3.5, "boards": {"881101.TI": {"name": "半导体", "amv_pct": 8.8}}},
            ],
            "20261211": [{"ts": "2026-12-11 10:00:00", "all": 9.9, "boards": {}}],
        },
    }
    res = replay_amv.build_sector_track_doc(md, _FakeSimCtx(as_of_date="20261210", as_of_time="10:00:00"), raw_doc)
    assert res is not None
    assert res["meta"]["synthesized"] is False
    assert "20261211" not in res["dates"]
    frames = res["dates"]["20261210"]
    assert len(frames) == 2
    assert frames[-1]["ts"] == "2026-12-10 10:00:00"
    assert all(f["ts"] <= "2026-12-10 10:00:00" for f in frames)


def test_replay_amv_causal_synthesis_and_o1_slicing(tmp_path: Path) -> None:
    """当日无真实快照时：基于严格 < d8 的 T-1 基线 + 5m 分钟线因果合成，O(1) 切片零未来泄露。"""
    replay_amv.clear_cache()
    md = _FakeMD(_make_amv_db(tmp_path))

    pre = replay_amv.preload_day(md, "u_test", "20261210")
    assert pre["ok"] is True and pre["source"] == "synth" and pre["boards"] == 2 and pre["stocks"] == 3

    # 10:00 切片
    doc_1000 = replay_amv.build_sector_track_doc(md, _FakeSimCtx(as_of_date="20261210", as_of_time="10:00:00"), {"dates": {}})
    assert doc_1000 is not None and doc_1000["meta"]["synthesized"] is True
    f_1000 = doc_1000["dates"]["20261210"]
    assert f_1000 and all(f["ts"] <= "2026-12-10 10:00:00" for f in f_1000)
    last_1000 = f_1000[-1]
    semi = last_1000["boards"]["881101.TI"]
    med = last_1000["boards"]["881102.TI"]
    # 10:00: 688256 (+3%, w=400), 300308 (+1.5%, w=200) => chg_w = (400*3 + 200*1.5)/600 = 2.5%, chg_e = 2.25%
    assert semi["chg_w"] == pytest.approx(2.5, abs=1e-3)
    assert semi["chg_e"] == pytest.approx(2.25, abs=1e-3)
    assert semi["amv_pct"] == pytest.approx(2.5, abs=1e-3)
    assert med["amv_pct"] == pytest.approx(-2.0, abs=1e-3)
    assert semi["contrib"] > 0 and med["contrib"] < 0
    assert semi["amt_share"] > 0 and med["amt_share"] > 0
    assert last_1000["idx_chg"]["000001.SH"] == pytest.approx(0.5, abs=1e-2)

    # 14:30 切片：推进到下午，且逐股快照与板块快照一致
    sec_1430 = replay_amv.build_amv_live_sectors(md, _FakeSimCtx(as_of_date="20261210", as_of_time="14:30:00"))
    assert sec_1430["base_amv"] == pytest.approx(1000.0, abs=1e-2)  # 绝非未来日 9999.0
    assert sec_1430["sectors"]["881101.TI"]["amv_pct"] > semi["amv_pct"]

    snap_1000 = replay_amv.build_amv_stocks_snapshot(md, _FakeSimCtx(as_of_date="20261210", as_of_time="10:00:00"))
    assert snap_1000 is not None
    assert snap_1000["date"] == "2026-12-10"
    assert snap_1000["stocks"]["688256"][0] == pytest.approx(400.0 * 1.03, abs=1e-2)
    assert snap_1000["stocks"]["600276"][0] == pytest.approx(400.0 * 0.98, abs=1e-2)
    assert snap_1000["all_amv"] == pytest.approx(400 * 1.03 + 200 * 1.015 + 400 * 0.98, abs=1e-2)

    replay_amv.clear_cache("u_test")


def test_amv_backend_and_research_replay_watermark_isolation(tmp_path: Path) -> None:
    """amv/backend.py::build_daily 与 amv/research.py 在回放态按水线严格截断且不污染实盘缓存。"""
    db_path = _make_amv_db(tmp_path)
    sim_ctx = _FakeSimCtx(as_of_date="20261210", as_of_time="10:00:00", daily_watermark="20261209")

    class _FakeAmvLive:
        def snapshot(self) -> dict[str, Any]:
            return {
                "date": "2026-12-10",
                "asof": "2026-12-10 10:00:00",
                "all_amv": 1007.0,
                "stocks": {
                    "688256": (412.0, 100.0, 1000.0),
                    "300308": (203.0, 50.0, 500.0),
                    "600276": (392.0, 100.0, 1000.0),
                },
            }

        def last_error(self) -> None:
            return None

    class _FakeCtx:
        amv_live = _FakeAmvLive()

        class sim:  # noqa: N801
            @staticmethod
            def is_replay() -> bool:
                return True

            @staticmethod
            def current() -> Any:
                return sim_ctx

        @staticmethod
        def db_read(name: str) -> sqlite3.Connection:
            return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)

        @staticmethod
        def panel_json(name: str) -> dict[str, Any]:
            return {}

        @staticmethod
        def lib(name: str) -> Any:
            if name == "amv_contrib":
                class _C:
                    @staticmethod
                    def parts(x0: float, x1: float, a0: Any, sh0: Any, a1: Any, sh1: Any) -> list[float]:
                        return [x1 - x0, 0.0, 0.0, 0.0, 0.0]
                return _C
            if name == "amv_regime":
                class _R:
                    @staticmethod
                    def sma(arr: list[Any], n: int) -> list[Any]:
                        return list(arr)
                return _R
            raise KeyError(name)

    # 1) build_daily 严格截断 <= 2026-12-09，绝不含 2026-12-10 / 2026-12-11
    daily = amv_backend.build_daily(_FakeCtx(), days=30)
    assert daily["dates"] == ["2026-12-07", "2026-12-08", "2026-12-09"]
    assert all(d <= "2026-12-09" for d in daily["dates"])

    # 2) build_amv_research 基线严格 <= 2026-12-09，且消费 sim_amv_live 逐股快照
    amv_research._rc._RS_CACHE.clear()
    orig_pool = amv_research._rc._rs_pool
    try:
        amv_research._rc._rs_pool = lambda ctx, lvl: (
            {"881101.TI": "半导体", "881102.TI": "医药"},
            {"881101.TI": ["688256", "300308"], "881102.TI": ["600276"]},
            "二级行业",
        )
        res = amv_backend.build_amv_research(_FakeCtx(), level="L2", days=10, live=1)
    finally:
        amv_research._rc._rs_pool = orig_pool

    assert res["ok"] is True
    assert res["live_mode"] is True
    assert res["prev"] == "2026-12-09"
    assert res["live_date"] == "2026-12-10"
    assert res["asof"] == "2026-12-10 10:00:00"
    assert res["boards"][0]["c"] == "881101.TI" and res["boards"][0]["contrib"] > 0
