# -*- coding: utf-8 -*-
"""app/plugins/sim/tests/test_market_data.py · Parquet 读数、动态重锚定前复权、盘中合成与防剧透环境单测。"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.core import paths as core_paths
from app.plugins.sim.market_data import SimMarketData, reanchor_qfq_price


class _FakeCtx:
    """隔离测试用 PluginContext，严格检验历史态绝不读取 *_latest.json。"""

    def __init__(
        self,
        *,
        dbs: dict[str, Path],
        parquet_dirs: dict[str, Path],
        panels: dict[str, dict[str, Any]] | None = None,
        jsons: dict[str, Any] | None = None,
        text_dirs: dict[str, Path] | None = None,
        outputs: dict[tuple[str, str], Any] | None = None,
        libs: dict[str, Any] | None = None,
        forbid_latest: bool = False,
    ) -> None:
        self._dbs = dbs
        self._parquet_dirs = parquet_dirs
        self._panels = panels or {}
        self._jsons = jsons or {}
        self._text_dirs = text_dirs or {}
        self._outputs = outputs or {}
        self._libs = libs or {}
        self.forbid_latest = forbid_latest
        self.panel_reads: list[str] = []

    def parquet_dir(self, name: str) -> Path:
        if name not in self._parquet_dirs:
            raise FileNotFoundError(name)
        return self._parquet_dirs[name]

    def db_read(self, name: str) -> sqlite3.Connection:
        if name not in self._dbs:
            raise FileNotFoundError(name)
        conn = sqlite3.connect(str(self._dbs[name]))
        conn.row_factory = sqlite3.Row
        return conn

    def panel_json(self, name: str) -> dict[str, Any]:
        self.panel_reads.append(name)
        if self.forbid_latest and name.endswith("_latest"):
            raise AssertionError(f"历史回放态严禁读取实时快照: {name}")
        if name not in self._panels:
            raise FileNotFoundError(name)
        return self._panels[name]

    def json_read(self, name: str) -> Any:
        if name not in self._jsons:
            raise FileNotFoundError(name)
        return self._jsons[name]

    def text_dir(self, name: str) -> Path:
        if name not in self._text_dirs:
            raise FileNotFoundError(name)
        return self._text_dirs[name]

    def output_read(self, plugin_id: str, name: str, default: Any = None) -> Any:
        return self._outputs.get((plugin_id, name), default)

    def lib(self, name: str) -> Any:
        if name not in self._libs:
            raise KeyError(name)
        return self._libs[name]


class _StubAmvRegimeLib:
    @staticmethod
    def compute_regime(dates: list[str], totals: list[float]) -> dict[str, Any]:
        n = len(totals)
        ma = [sum(totals[max(0, i - 9):i + 1]) / min(i + 1, 10) for i in range(n)]
        pct = [None] + [(totals[i] / totals[i - 1] - 1.0) for i in range(1, n)]
        state = ["多" if totals[i] >= ma[i] else "空" for i in range(n)]
        return {"state": state, "ma": ma, "pct": pct, "switches": [{"date": dates[-1], "dir": state[-1]}]}


def _build_fixtures(tmp_path: Path) -> tuple[dict[str, Path], dict[str, Path], Path]:
    # 1. track_pool.db（含拆股 m=1.45 与分红 c=2.576 与情绪）
    tp_db = tmp_path / "track_pool.db"
    conn = sqlite3.connect(tp_db)
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL)")
    conn.execute("CREATE TABLE factor (ts_code TEXT, trade_date TEXT, qfq_scale REAL, qfq_offset REAL)")
    conn.execute("CREATE TABLE corp_action (ts_code TEXT, event_date INTEGER, m REAL, c REAL)")
    conn.execute(
        "CREATE TABLE sentiment (trade_date TEXT, ts TEXT, stage TEXT, stage_note TEXT, zt_total REAL, "
        "dt_total REAL, height REAL, lb2plus REAL, up_cnt REAL, down_cnt REAL, reseal_rate REAL, premium REAL)"
    )
    # 000858.SZ：20250123 派息 2.576，未来 20250601 还有额外 8.3267 派息
    conn.executemany(
        "INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)",
        [
            ("000858.SZ", "20250121", 134.85, 135.0, 132.5, 133.39, 1000000, 1.33e8),
            ("000858.SZ", "20250122", 132.95, 133.5, 130.0, 130.35, 1200000, 1.56e8),
            ("000858.SZ", "20250123", 129.00, 131.0, 128.0, 128.65, 1500000, 1.93e8),
            ("000858.SZ", "20250124", 127.80, 129.0, 127.0, 127.72, 1100000, 1.41e8),
            # 688603.SH：20250106 10送4.5（m=1.45）
            ("688603.SH", "20250103", 117.50, 118.0, 113.0, 114.05, 500000, 5.7e7),
            ("688603.SH", "20250106", 79.00, 80.0, 69.5, 70.06, 800000, 5.9e7),
        ],
    )
    conn.executemany(
        "INSERT INTO factor VALUES (?,?,?,?)",
        [
            ("000858.SZ", "20250121", 1.0, -10.9027),
            ("000858.SZ", "20250122", 1.0, -10.9027),
            ("000858.SZ", "20250123", 1.0, -8.3267),
            ("000858.SZ", "20250124", 1.0, -8.3267),
            ("688603.SH", "20250103", 0.46285582, -0.34194228),
            ("688603.SH", "20250106", 0.67114094, -0.34194228),
        ],
    )
    conn.execute("INSERT INTO corp_action VALUES ('000858.SZ', 20250123, 1.0, 2.576)")
    conn.executemany(
        "INSERT INTO sentiment VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            ("20250122", "close", "发酵", "涨停65", 65, 5, 5, 14, 3500, 1500, 72.0, 2.5),
            ("20250123", "close", "退潮", "跌停25", 22, 25, 3, 4, 1200, 3800, 40.0, -1.8),
        ],
    )
    conn.commit()
    conn.close()

    # 2. amv_board.db
    amv_db = tmp_path / "amv_board.db"
    conn = sqlite3.connect(amv_db)
    conn.execute("CREATE TABLE daily_total (date TEXT, total REAL)")
    conn.execute("CREATE TABLE sector_daily (date TEXT, level TEXT, code TEXT, name TEXT, amv REAL, share REAL, rank INTEGER, d1 REAL, d5 REAL, d20 REAL)")
    conn.execute("CREATE TABLE stock_top (date TEXT, sector_code TEXT, stock_code TEXT, stock_name TEXT, amt REAL, contrib REAL, rank INTEGER)")
    conn.executemany(
        "INSERT INTO daily_total VALUES (?,?)",
        [
            ("2025-01-20", 100.0),
            ("2025-01-21", 105.0),
            ("2025-01-22", 112.0),
            ("2025-01-23", 95.0),
        ],
    )
    conn.executemany(
        "INSERT INTO sector_daily VALUES (?,?,?,?,?,?,?,?,?,?)",
        [
            ("2025-01-22", "L2", "881121.TI", "半导体", 50.0, 0.08, 1, 0.045, 0.12, 0.2),
            ("2025-01-22", "CONCEPT", "885900.TI", "算力", 45.0, 0.07, 2, 0.032, 0.09, 0.15),
        ],
    )
    conn.execute("INSERT INTO stock_top VALUES ('2025-01-22', '881121.TI', '000858', '五粮液', 5e9, 0.01, 2)")
    conn.commit()
    conn.close()

    # 3. news.db
    news_db = tmp_path / "news.db"
    conn = sqlite3.connect(news_db)
    conn.execute("CREATE TABLE news_raw (uid TEXT, trade_date TEXT, source_ts INTEGER, title TEXT)")
    conn.executemany(
        "INSERT INTO news_raw VALUES (?,?,?,?)",
        [("n1", "20250122", 1737510000, "快讯1"), ("n2", "20250123", 1737596400, "快讯2")],
    )
    conn.commit()
    conn.close()

    # 4. Parquet（1m 用 int32 trade_date，5m 用 string trade_date 测试双类型自适应！）
    d1m = tmp_path / "tdx_1m"
    d5m = tmp_path / "tdx_5m"
    d1m.mkdir()
    d5m.mkdir()
    t1m = pa.table({
        "trade_date": pa.array([20250123, 20250123, 20250123], type=pa.int32()),
        "hhmm": pa.array([931, 1030, 1455], type=pa.int32()),
        "open": pa.array([129.0, 130.0, 128.5], type=pa.float32()),
        "high": pa.array([130.2, 131.0, 129.0], type=pa.float32()),
        "low": pa.array([128.8, 129.5, 128.0], type=pa.float32()),
        "close": pa.array([130.0, 130.5, 128.65], type=pa.float32()),
        "vol_lots": pa.array([1000.0, 2000.0, 3000.0], type=pa.float32()),
        "amount": pa.array([1.29e7, 2.61e7, 3.86e7], type=pa.float32()),
    })
    pq.write_table(t1m, d1m / "000858.parquet")

    t5m = pa.table({
        "trade_date": pa.array(["20250122", "20250123"], type=pa.string()),
        "hhmm": pa.array([935, 935], type=pa.int32()),
        "open": pa.array([132.95, 129.0], type=pa.float32()),
        "high": pa.array([133.5, 130.5], type=pa.float32()),
        "low": pa.array([132.0, 128.5], type=pa.float32()),
        "close": pa.array([133.0, 130.0], type=pa.float32()),
        "vol_lots": pa.array([500.0, 800.0], type=pa.float32()),
        "amount": pa.array([6.65e6, 1.04e7], type=pa.float32()),
    })
    pq.write_table(t5m, d5m / "000858.parquet")

    # 5. daily_review 目录
    rdir = tmp_path / "daily_review"
    rdir.mkdir()
    (rdir / "日复盘 2025-01-22.md").write_text("# 日复盘 2025-01-22\n主线半导体发酵", encoding="utf-8")
    (rdir / "日复盘 2025-01-23.md").write_text("# 日复盘 2025-01-23\n退潮分歧", encoding="utf-8")

    return {"track_pool.db": tp_db, "amv_board.db": amv_db, "news.db": news_db}, {"tdx_1m": d1m, "tdx_5m": d5m}, rdir


def test_dynamic_reanchor_qfq_zero_future_leak(tmp_path: Path) -> None:
    dbs, pdirs, rdir = _build_fixtures(tmp_path)
    ctx = _FakeCtx(dbs=dbs, parquet_dirs=pdirs, text_dirs={"daily_review": rdir})
    md = SimMarketData(ctx)

    # 1. 派息验证：以 20250123 为锚点，20250123 图价 === 原始价 128.65，20250122 恰好扣除 2.576（不受未来 8.3267 影响）
    bars_div = md.get_daily_bars("000858.SZ", "20250123", adjust="qfq_at_asof")
    assert [b["trade_date"] for b in bars_div] == ["20250121", "20250122", "20250123"]
    assert bars_div[-1]["close"] == 128.65
    assert bars_div[-1]["raw_close"] == 128.65
    assert bars_div[-2]["close"] == pytest.approx(130.35 - 2.576, abs=0.01)
    assert bars_div[-2]["raw_close"] == 130.35

    # 2. 送转验证：688603.SH 在 20250106 送 4.5 股（m=1.45）
    bars_split = md.get_daily_bars("688603.SH", "20250106", adjust="qfq_at_asof")
    assert bars_split[-1]["close"] == 70.06
    assert bars_split[-2]["close"] == pytest.approx(114.05 / 1.45, abs=0.02)

    # 纯函数校验
    assert reanchor_qfq_price(100.0, 0.5, -2.0, 0.5, -2.0) == 100.0


def test_intraday_parquet_type_adaptation_and_unclosed_bar_synthesis(tmp_path: Path) -> None:
    dbs, pdirs, rdir = _build_fixtures(tmp_path)
    ctx = _FakeCtx(
        dbs=dbs,
        parquet_dirs=pdirs,
        jsons={"stock_names": {"names": {"000858": "五粮液"}, "etfs": {"510300": "沪深300ETF"}}},
        text_dirs={"daily_review": rdir},
    )
    md = SimMarketData(ctx)
    assert md.get_stock_name("000858.SZ") == "五粮液"
    assert md.get_stock_name("510300.SH") == "沪深300ETF"

    # 10:30 截断：只应看到 09:31 与 10:30 两根 1m，绝不泄露 14:55 的 128.0 最低价！
    pack = md.get_bars_with_intraday_synthesis("000858.SZ", "20250123", as_of_time="10:30:00")
    assert pack["intraday_freq"] == "1m"
    assert len(pack["intraday_bars"]) == 2
    today_bar = pack["today_bar"]
    assert today_bar is not None and today_bar["synthesized"] is True
    assert today_bar["open"] == 129.0
    assert today_bar["high"] == 131.0
    assert today_bar["low"] == 128.8  # 14:55 的 128.0 未泄露！
    assert today_bar["close"] == 130.5
    assert today_bar["volume"] == 300000.0  # (1000+2000) lots * 100
    assert pack["prev_close"] == pytest.approx(130.35 - 2.576, abs=0.01)
    assert pack["limit_up"] is not None and pack["limit_down"] is not None

    # 5m string trade_date 自动适配回退（20250122 仅 5m 存在）
    pack_5m = md.get_intraday_bars("000858.SZ", "20250122", as_of_time="10:00:00", freq="auto")
    assert pack_5m["freq"] == "5m"
    assert len(pack_5m["bars"]) == 1

    # 无分钟数据股票在盘中 10:30 仅暴露开盘价（零未来高低收泄露）
    pack_no_min = md.get_bars_with_intraday_synthesis("688603.SH", "20250106", as_of_time="10:30:00")
    assert pack_no_min["intraday_unavailable"] is True
    assert pack_no_min["today_bar"]["open"] == 79.0
    assert pack_no_min["today_bar"]["close"] == 79.0  # 绝不泄露收盘 70.06！

    # 除权事件查询
    cas = md.get_corp_actions("000858.SZ", "20250122", "20250123")
    assert len(cas) == 1 and cas[0]["c"] == pytest.approx(2.576, abs=1e-4)


def test_env_snapshot_anti_lookahead_and_windows_detection(tmp_path: Path) -> None:
    dbs, pdirs, rdir = _build_fixtures(tmp_path)
    ctx = _FakeCtx(
        dbs=dbs,
        parquet_dirs=pdirs,
        panels={
            "amv_regime_latest": {"date": "2026-12-11", "state": "空"},
            "position_cap_latest": {"trade_date": "2026-12-11", "final_pct": 20},
            "panic_breadth": {
                "series": [
                    {"date": "20250122", "panic": 42.0, "state": "偏暖"},
                    {"date": "20250123", "panic": 88.0, "state": "恐慌"},
                ]
            },
        },
        outputs={
            ("thermometer", "index_880008_series"): {
                "series": [
                    {"date": "20250122", "close": 1200.0},
                    {"date": "20250123", "close": 1150.0},
                ]
            }
        },
        text_dirs={"daily_review": rdir},
        libs={"amv_regime": _StubAmvRegimeLib()},
        forbid_latest=True,
    )
    md = SimMarketData(ctx)

    # 20250123 盘中 10:30 回放：水位必须回退到 20250122，绝不读 *_latest.json，也不泄露 20250123 退潮数据！
    env = md.build_env_snapshot("20250123", "10:30:00", is_live=False, focus_ts_code="000858.SZ")
    assert env["daily_watermark"] == "20250122"
    assert env["regime"]["state"] == "多"
    assert env["sentiment"]["stage"] == "发酵"
    assert env["panic_breadth"]["date"] == "20250122"
    assert env["index_880008"][-1]["date"] == "20250122"
    assert len(env["top_sectors"]) == 2
    assert env["top_sectors"][0]["name"] == "半导体"
    assert len(env["stock_sector_ranks"]) == 1
    assert env["gate_status"] == "green"
    assert "amv_regime_latest" not in ctx.panel_reads
    assert "position_cap_latest" not in ctx.panel_reads

    # 15:00 收盘后水位推进至 20250123（空 + 退潮 → red）
    env_close = md.build_env_snapshot("20250123", "15:00:00", is_live=False)
    assert env_close["daily_watermark"] == "20250123"
    assert env_close["regime"]["state"] == "空"
    assert env_close["sentiment"]["stage"] == "退潮"
    assert env_close["gate_status"] == "red"

    # 窗口探测与日复盘读取
    win = md.detect_data_windows()
    assert win["full_fidelity"]["available"] is True
    assert win["full_fidelity"]["start"] == "20250122"
    assert win["full_fidelity"]["end"] == "20250123"
    assert win["campaign_65d"]["available"] is True
    assert win["dojo_2y"]["available"] is True

    rev = md.get_daily_review("20250122")
    assert rev["found"] is True and "主线半导体发酵" in rev["content"]


def test_real_disk_parquet_smoke_if_available() -> None:
    """若本机存在真实 data/cache/tdx_5m，实测 int32 predicate pushdown 毫秒读数。"""
    p5 = core_paths.DATA_DIR / "cache" / "tdx_5m"
    if not (p5 / "000001.parquet").is_file():
        pytest.skip("本机无 tdx_5m/000001.parquet，跳过实盘数据冒烟")
    md = SimMarketData(ctx=None, parquet_dirs={"tdx_5m": p5})
    res = md.get_intraday_bars("000001.SZ", "20261210", as_of_time="10:30:00", freq="5m")
    assert res["freq"] == "5m"
    assert len(res["bars"]) > 0
    assert all(b["hhmm"] <= 1030 for b in res["bars"])
    assert res["bars"][0]["volume"] == pytest.approx(res["bars"][0]["vol_lots"] * 100.0, abs=0.1)
