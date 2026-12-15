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


def test_v2_mem_cache_index_isolation_3tier_1m_pit_and_selection(tmp_path: Path) -> None:
    """验证 V2 数据枢纽：指数/个股不串台、三级 1m 路由、PIT 防未来除权、纯在线选股/ETF 与异动定位。"""
    import datetime as _dt
    import types as _types

    # 构造本地 000001.parquet（平安银行 12.5 元），验证 000001.SH（上证指数 3300 点）绝不串台读它！
    d1m = tmp_path / "tdx_1m"
    d1m.mkdir()
    pq.write_table(
        pa.table({
            "trade_date": pa.array([20260408], type=pa.int32()),
            "hhmm": pa.array([931], type=pa.int32()),
            "open": pa.array([12.5], type=pa.float32()),
            "high": pa.array([12.6], type=pa.float32()),
            "low": pa.array([12.4], type=pa.float32()),
            "close": pa.array([12.55], type=pa.float32()),
            "vol_lots": pa.array([500.0], type=pa.float32()),
            "amount": pa.array([625000.0], type=pa.float32()),
        }),
        d1m / "000001.parquet",
    )

    rpc_log: list[str] = []

    def _fake_hist(fn_name: str, *args: Any, **kwargs: Any) -> Any:
        rpc_log.append(fn_name)
        if fn_name == "workdays.trading_days":
            s_d = _dt.date.fromisoformat(args[0])
            e_d = _dt.date.fromisoformat(args[1])
            days: list[_dt.date] = []
            cur = s_d
            while cur <= e_d:
                if cur.weekday() < 5:
                    days.append(cur)
                cur += _dt.timedelta(days=1)
            return days
        if fn_name == "bars.get":
            codes = args[0] if isinstance(args[0], list) else [args[0]]
            period = kwargs.get("period", "1d")
            out: dict[str, Any] = {}
            for g in codes:
                if period == "1m":
                    bars = [
                        _types.SimpleNamespace(
                            time=_dt.datetime(2026, 4, 8, 9, 31),
                            open=3300.0 if g == "sh000001" else 100.0,
                            high=3305.0 if g == "sh000001" else 101.0,
                            low=3295.0 if g == "sh000001" else 99.5,
                            close=3302.0 if g == "sh000001" else 100.5,
                            volume_lots=1000.0, amount=1e9,
                        ),
                        _types.SimpleNamespace(
                            time=_dt.datetime(2026, 4, 8, 9, 35),
                            open=3302.0 if g == "sh000001" else 100.5,
                            high=3310.0 if g == "sh000001" else 103.5,  # +3% 异动
                            low=3300.0 if g == "sh000001" else 100.4,
                            close=3308.0 if g == "sh000001" else 103.0,
                            volume_lots=5000.0, amount=1.5e9,
                        ),
                    ]
                    out[g] = _types.SimpleNamespace(bars=bars)
                else:
                    # 生成 25 天日线（模拟 600519 在 2025-06-26 除息 28 元，以及 2026-06-26 未来除息 30 元）
                    if g == "sh600519":
                        bars = [
                            _types.SimpleNamespace(time=_dt.datetime(2025, 6, 25), open=1528.0, high=1530.0, low=1520.0, close=1528.0, volume_lots=1000.0, amount=1.5e9),
                            _types.SimpleNamespace(time=_dt.datetime(2025, 6, 26), open=1500.0, high=1505.0, low=1495.0, close=1500.0, volume_lots=1200.0, amount=1.8e9),
                            _types.SimpleNamespace(time=_dt.datetime(2026, 6, 26), open=1470.0, high=1475.0, low=1465.0, close=1470.0, volume_lots=1100.0, amount=1.6e9),
                        ]
                    else:
                        bars = [
                            _types.SimpleNamespace(
                                time=_dt.datetime(2026, 3, 1) + _dt.timedelta(days=i),
                                open=10.0 + i * 0.1, high=10.3 + i * 0.1, low=9.8 + i * 0.1, close=10.1 + i * 0.1,
                                volume_lots=10000.0 + i * 200.0, amount=1e8,
                            )
                            for i in range(25)
                        ]
                    out[g] = _types.SimpleNamespace(bars=bars)
            return out if isinstance(args[0], list) else out[codes[0]]
        if fn_name == "minutes.history":
            codes = args[0] if isinstance(args[0], list) else [args[0]]
            pts = [
                _types.SimpleNamespace(time_label="09:31", price=14.0, volume=100),
                _types.SimpleNamespace(time_label="09:32", price=14.2, volume=200),
            ]
            out = {g: _types.SimpleNamespace(points=pts) for g in codes}
            return out if isinstance(args[0], list) else out[codes[0]]
        if fn_name == "corporate.adjustment_factors":
            # 2025-06-26 除息 -28.0；未来 2026-06-26 除息 -30.0（严格仅对 < ex_date 生效）
            return _types.SimpleNamespace(items=[
                _types.SimpleNamespace(date="2025-06-26", qfq_scale=1.0, qfq_offset=-58.0),
                _types.SimpleNamespace(date="2026-06-26", qfq_scale=1.0, qfq_offset=-30.0),
            ])
        if fn_name == "helpers.index_members":
            return ["sh600519", "sz000858", "sz300750"]
        return None

    fake_ctx = _types.SimpleNamespace(
        quotes=_types.SimpleNamespace(hist_call=_fake_hist),
        parquet_dir=lambda name: d1m if name == "tdx_1m" else (_ for _ in ()).throw(FileNotFoundError(name)),
    )
    md = SimMarketData(ctx=fake_ctx, parquet_dirs={"tdx_1m": d1m})
    # 让 trading_days_gap 对 20260408 判为近端（<=95d），对 20210105 判为远端（>95d）
    md.mem_cache.trading_days_gap = lambda d8: 5 if str(d8) >= "20260101" else 500  # type: ignore[method-assign]

    # 1. 指数不串台：000001.SH 名称为上证指数，且 1m 价格 ~3300 而非平安银行 12.55！
    assert md.get_stock_name("000001.SH") == "上证指数"
    idx_1m = md.get_intraday_1m("000001.SH", "20260408", as_of_time="09:35:00", session_id="s1")
    assert idx_1m["freq"] == "1m"
    assert idx_1m["bars"][0]["close"] == pytest.approx(3302.0, abs=0.1)

    # 平安银行 000001.SZ 命中本地 1m parquet
    stk_1m = md.get_intraday_1m("000001.SZ", "20260408", as_of_time="09:35:00", session_id="s1")
    assert stk_1m["freq"] == "1m"
    assert stk_1m["bars"][0]["close"] == pytest.approx(12.55, abs=0.05)

    # 2. >95 交易日自动切 minutes.history
    old_1m = md.get_intraday_1m("600519.SH", "20210105", as_of_time="09:35:00", session_id="s1")
    assert old_1m["freq"] == "1m_hist"
    assert "minutes.history" in rpc_log
    assert len(old_1m["bars"]) == 2 and old_1m["bars"][-1]["close"] == pytest.approx(14.2, abs=0.01)

    # 3. PIT 防未来除权：以 20250626 为锚点，20250626 自身=1500（零受 2026-06-26 未来 -30 除息影响！），20250625=1528-28=1500
    pit_bars = md.get_daily_bars("600519.SH", "20250626", limit=5, adjust="qfq_at_asof", session_id="s1")
    assert [b["trade_date"] for b in pit_bars] == ["20250625", "20250626"]
    assert pit_bars[-1]["close"] == pytest.approx(1500.0, abs=0.05)
    assert pit_bars[-2]["close"] == pytest.approx(1500.0, abs=0.05)

    # 4. 异动定位：000858.SZ 在 09:35 跳升 +3% -> 精准定位 09:35
    hit = md.find_next_anomaly_time(["000858.SZ"], "20260408", "09:31:00", session_id="s1")
    assert hit is not None and hit["time"] == "09:35"

    # 5. 纯在线零库选股/ETF：验证 40~80 只活跃股池且全部填写真实/估算 mcap_yi（绝不为 None）
    sel_s = md.build_replay_selection_stocks("20260325", "15:00:00", session_id="s1")
    assert sel_s["stats"]["scored"] >= 50
    active_rows = sel_s["groups"][0]["rows"]
    assert len(active_rows) >= 50
    assert all(isinstance(r.get("mcap_yi"), (int, float)) and r["mcap_yi"] > 0 for r in active_rows)
    assert any(50.0 <= float(r["mcap_yi"]) <= 3000.0 for r in active_rows)
    sel_e = md.build_replay_selection_etfs("20260325", "15:00:00", session_id="s1")
    assert len(sel_e["rows"]) >= 1

    # 6. 清空会话缓存立即释放 RAM
    md.clear_mem_cache("s1")
    assert "s1" not in md.mem_cache._sessions


def test_v2_replay_selection_stocks_dedup_and_real_mcap_from_db(tmp_path: Path) -> None:
    """验证本地 DB 路径下 stock_top 跨多板块去重（不重复计数）并按 stock_state.sh 算真实 mcap_yi。"""
    dbs, pdirs, rdir = _build_fixtures(tmp_path)
    # 往 amv_board.db 补充 stock_state 表与多板块重复 stock_top 行（模拟真实多概念归属）
    conn_a = sqlite3.connect(dbs["amv_board.db"])
    conn_a.execute("CREATE TABLE stock_state (stock TEXT, date TEXT, alive REAL, sh REAL)")
    conn_a.execute("INSERT INTO stock_state VALUES ('000858', '2025-01-22', 1.0, 3.88e9)")
    for i in range(15):
        conn_a.execute(
            "INSERT INTO stock_top VALUES ('2025-01-22', ?, '000858', '五粮液', 5e9, 0.01, 1)",
            (f"8859{i:02d}.TI",),
        )
    conn_a.commit()
    conn_a.close()

    ctx = _FakeCtx(dbs=dbs, parquet_dirs=pdirs, text_dirs={"daily_review": rdir})
    md = SimMarketData(ctx)
    doc = md.build_replay_selection_stocks("20250123", "10:30:00", session_id="s_db")
    rows = doc["groups"][0]["rows"]
    wly = [r for r in rows if r["code"] == "000858.SZ"]
    assert len(wly) == 1  # 多概念归属不重复
    # 3.88e9 股 * 130.35 元 / 1e8 = 5057.6 亿元（真实流通市值，绝非 None）
    assert wly[0]["mcap_yi"] == pytest.approx(3.88e9 * 130.35 / 1e8, abs=1.0)


def test_v3_auction_anti_lookahead_index_minutes_amount_and_breadth_fixes(tmp_path: Path) -> None:
    """验证 V3：09:15–09:25 集合竞价防未来截断、尾盘竞价剔除、负缓存、指数 minutes.history 金额与 880005/06/09 修复。"""
    import datetime as _dt
    import types as _types

    rpc_calls: list[tuple[str, Any]] = []

    def _fake_hist(fn_name: str, *args: Any, **kwargs: Any) -> Any:
        rpc_calls.append((fn_name, args))
        if fn_name == "auctions.series":
            glb, iso = args[0], args[1]
            if glb == "sz300059" and iso == "2026-12-11":
                return _types.SimpleNamespace(points=[
                    _types.SimpleNamespace(time_label="09:15:00", price=18.27, matched_volume=676.0, unmatched_volume=243.0, unmatched_direction_raw=-1),
                    _types.SimpleNamespace(time_label="09:20:00", price=18.30, matched_volume=1200.0, unmatched_volume=80.0, unmatched_direction_raw=1),
                    _types.SimpleNamespace(time_label="09:20:03", price=18.35, matched_volume=1300.0, unmatched_volume=50.0, unmatched_direction_raw=1),
                    _types.SimpleNamespace(time_label="09:24:57", price=18.40, matched_volume=2500.0, unmatched_volume=10.0, unmatched_direction_raw=0),
                    # 尾盘竞价（绝不允许进入早盘竞价返回！）
                    _types.SimpleNamespace(time_label="14:57:00", price=19.99, matched_volume=9999.0, unmatched_volume=0.0, unmatched_direction_raw=0),
                    _types.SimpleNamespace(time_label="14:59:57", price=20.00, matched_volume=8888.0, unmatched_volume=0.0, unmatched_direction_raw=0),
                    # 非法 0 价点
                    _types.SimpleNamespace(time_label="09:16:00", price=0.0, matched_volume=10.0, unmatched_volume=0.0, unmatched_direction_raw=0),
                ])
            return _types.SimpleNamespace(points=[])
        if fn_name == "bars.get":
            codes = args[0] if isinstance(args[0], list) else [args[0]]
            period = kwargs.get("period", "1d")
            out: dict[str, Any] = {}
            for g in codes:
                if period == "1m":
                    if g == "sh880005":
                        out[g] = _types.SimpleNamespace(bars=[
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 9, 31), open=2100.0, high=5583.0, low=180.0, close=3000.0, volume_lots=0.0, amount=1e11),
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 14, 57), open=2920.0, high=2930.0, low=176.0, close=2924.0, volume_lots=0.0, amount=2e11),
                            # 14:58–14:59 尾盘竞价冻结：o=h=l=c=2924（旧逻辑错当 flat=2924 致 down 错成 0/3！）
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 14, 58), open=2924.0, high=2924.0, low=2924.0, close=2924.0, volume_lots=0.0, amount=5e10),
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 14, 59), open=2924.0, high=2924.0, low=2924.0, close=2924.0, volume_lots=0.0, amount=5e10),
                        ])
                    elif g == "sh880006":
                        out[g] = _types.SimpleNamespace(bars=[
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 9, 31), open=5.0, high=40.0, low=20.0, close=35.0, volume_lots=0.0, amount=0.0),
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 14, 59), open=60.0, high=62.0, low=59.0, close=61.0, volume_lots=0.0, amount=0.0),
                        ])
                else:
                    out[g] = _types.SimpleNamespace(bars=[])
            return out if isinstance(args[0], list) else out.get(codes[0])
        if fn_name == "minutes.history":
            codes = args[0] if isinstance(args[0], list) else [args[0]]
            iso = args[1]
            out = {}
            for g in codes:
                if g == "sh880009":
                    pc = 1000.0 if iso >= "2026-11-30" else 698.91
                    out[g] = _types.SimpleNamespace(prev_close=pc, points=[
                        _types.SimpleNamespace(time_label="09:31", price=1001.72 if iso >= "2026-11-30" else 663.45, volume=100.0),
                    ])
                elif g == "sh880005":
                    # 指数 minutes.history volume 单位为万元 -> amt 必须 = vl * 10000（而非 px*vl*100）
                    out[g] = _types.SimpleNamespace(prev_close=2790.0, points=[
                        _types.SimpleNamespace(time_label="09:31", price=2800.0, volume=50000.0),
                    ])
            return out if isinstance(args[0], list) else out.get(codes[0])
        return None

    fake_ctx = _types.SimpleNamespace(quotes=_types.SimpleNamespace(hist_call=_fake_hist))
    md = SimMarketData(ctx=fake_ctx)
    md.mem_cache.trading_days_gap = lambda d8: 2 if str(d8) >= "20260101" else 400  # type: ignore[method-assign]

    # 1. < 09:15:00 -> 返回 [] 且 0 RPC
    assert md.get_auction_series("300059.SZ", "20261211", "09:14:59", "s_auc") == []
    assert len(rpc_calls) == 0

    # 2. 09:20:00 -> 精确截断 tl <= 09:20:00，不含 09:20:03 及 14:57+
    a_mid = md.get_auction_series("300059.SZ", "20261211", "09:20:00", "s_auc")
    assert [x["t"] for x in a_mid] == ["20261211 09:15:00", "20261211 09:20:00"]
    assert a_mid[0] == {
        "t": "20261211 09:15:00",
        "price": 18.27,
        "matched": 676.0,
        "volume": 676.0,
        "amount": round(18.27 * 676.0, 2),
        "unmatched": 243.0,
        "un_dir": -1,
    }

    # 3. >= 09:26:00 -> 完整 09:15–09:25，绝不包含 14:57–15:00 尾盘竞价，且命中内存缓存不重复 RPC
    rpc_before = len(rpc_calls)
    a_full = md.get_auction_series("300059.SZ", "20261211", "15:00:00", "s_auc")
    assert len(rpc_calls) == rpc_before
    assert len(a_full) == 4
    assert all("09:15:00" <= x["t"][-8:] <= "09:25:59" for x in a_full)

    # 4. 历史指数（gap > 0）与 >340 交易日跳过 RPC；空结果写负缓存不重复 RPC
    assert md.get_auction_series("000300.SH", "20261211", "09:30:00", "s_auc") == []
    assert md.get_auction_series("300059.SZ", "20240105", "09:30:00", "s_auc") == []
    assert len(rpc_calls) == rpc_before
    assert md.get_auction_series("600519.SH", "20261211", "09:30:00", "s_auc") == []
    cnt_after_miss = len(rpc_calls)
    assert md.get_auction_series("600519.SH", "20261211", "09:30:00", "s_auc") == []
    assert len(rpc_calls) == cnt_after_miss

    # 5. clear() 同步清空 auction 缓存
    assert md.mem_cache.stats("s_auc")["auction"] >= 3
    md.clear_mem_cache("s_auc")
    assert md.mem_cache.stats("s_auc")["auction"] == 0

    # 6. 指数 minutes.history 金额修复（50000 万元 = 5e8 元，绝非 2800*50000*100 = 1.4e10）
    md.mem_cache.trading_days_gap = lambda _d8: 120  # type: ignore[method-assign]
    m5_old = md.get_intraday_1m("880005.SH", "20260401", as_of_time="09:35:00", session_id="s_br")
    assert m5_old["bars"][0]["amount"] == pytest.approx(5e8, abs=1.0)
    assert md.mem_cache.get_880009_prev_close("s_br", "20261120") == pytest.approx(698.91, abs=1e-4)
    assert md.mem_cache.get_880009_prev_close("s_br", "20261211") == pytest.approx(1000.0, abs=1e-4)

    # 7. get_breadth_880_replay 修复 14:58–14:59 冻结 flat bug 且盘中 limit_down 保持 None（绝不假填 0）
    md.mem_cache.trading_days_gap = lambda _d8: 2  # type: ignore[method-assign]
    br = md.get_breadth_880_replay("20261211", "14:59:00", session_id="s_br2")
    assert br["today"]["up"] == 2924
    assert br["today"]["flat"] == 176  # 延续 14:57 有效 flat，不被 14:58/59 冻结的 2924 污染！
    assert br["today"]["down"] == 5583 - 2924 - 176
    assert br["today"]["limit_up"] == 61
    assert br["today"]["limit_down"] is None  # 绝不假填 0！


def test_replay_selection_sector_concept_board_map_and_causal_regime(tmp_path: Path) -> None:
    """验证回放态选股输出结构化 sector/concept/board_map/badges，严格因果 <= w_iso 防未来泄露。"""
    import types as _types

    dbs, pdirs, rdir = _build_fixtures(tmp_path)

    # 补充 ths_board.db（含泛概念 融资融券 + 真实概念 固态电池）
    ths_path = tmp_path / "ths_board.db"
    con_t = sqlite3.connect(str(ths_path))
    con_t.execute("CREATE TABLE board (code TEXT, name TEXT, sw_level INTEGER)")
    con_t.execute("CREATE TABLE board_member (board_code TEXT, stock TEXT)")
    con_t.execute("CREATE TABLE concept (code TEXT, name TEXT, n_members INTEGER)")
    con_t.execute("CREATE TABLE concept_member (concept_code TEXT, stock TEXT)")
    con_t.execute("INSERT INTO board VALUES ('881173.TI', '白酒', 2)")
    con_t.execute("INSERT INTO board VALUES ('884073.TI', '高端白酒', 3)")
    con_t.execute("INSERT INTO board_member VALUES ('881173.TI', '000858')")
    con_t.execute("INSERT INTO board_member VALUES ('884073.TI', '000858')")
    con_t.execute("INSERT INTO concept VALUES ('885338.TI', '融资融券', 3500)")
    con_t.execute("INSERT INTO concept VALUES ('885901.TI', '消费复苏', 80)")
    con_t.execute("INSERT INTO concept_member VALUES ('885338.TI', '000858')")
    con_t.execute("INSERT INTO concept_member VALUES ('885901.TI', '000858')")
    con_t.commit()
    con_t.close()
    dbs["ths_board.db"] = ths_path

    # 补充 amv_board.db：写入 <= 2025-01-22 因果 L2 多头序列 + 2025-01-25 未来脏数据（绝不能被读取）
    con_a = sqlite3.connect(dbs["amv_board.db"])
    for idx_d, d_iso in enumerate(("2025-01-16", "2025-01-17", "2025-01-20", "2025-01-21", "2025-01-22")):
        con_a.execute(
            "INSERT OR IGNORE INTO daily_total (date, total) VALUES (?, ?)",
            (d_iso, 1e12 + idx_d * 1e10),
        )
        con_a.execute(
            "INSERT OR REPLACE INTO sector_daily (date, level, code, name, amv, share, rank, d1, d5, d20) "
            "VALUES (?, 'L2', '881173.TI', '白酒', ?, 0.05, 1, 0.01, 0.02, 0.03)",
            (d_iso, 100.0 + idx_d * 10.0),
        )
    con_a.execute(
        "INSERT OR REPLACE INTO sector_daily (date, level, code, name, amv, share, rank, d1, d5, d20) "
        "VALUES ('2025-01-22', 'CONCEPT', '885901.TI', '消费复苏', 50.0, 0.02, 5, 0.004, 0.0125, 0.02)"
    )
    # 未来日期 2025-01-25 注入崩盘脏数据
    con_a.execute("INSERT OR IGNORE INTO daily_total (date, total) VALUES ('2025-01-25', 1e10)")
    con_a.execute(
        "INSERT OR REPLACE INTO sector_daily (date, level, code, name, amv, share, rank, d1, d5, d20) "
        "VALUES ('2025-01-25', 'L2', '881173.TI', '白酒', 1.0, 0.001, 99, -0.5, -0.5, -0.5)"
    )
    con_a.commit()
    con_a.close()

    def _fake_compute_regime(dates: list[str], values: list[float]) -> dict[str, Any]:
        # 严格断言未泄露 2025-01-25 未来数据
        assert max(dates) <= "2025-01-22"
        state = "多" if values[-1] > values[0] else "空"
        return {"state": [state for _ in values]}

    ctx = _FakeCtx(dbs=dbs, parquet_dirs=pdirs, text_dirs={"daily_review": rdir})
    ctx.lib = lambda name: _types.SimpleNamespace(compute_regime=_fake_compute_regime) if name == "amv_regime" else None  # type: ignore[method-assign]
    md = SimMarketData(ctx)
    doc = md.build_replay_selection_stocks("20250123", "10:30:00", session_id="s_sec")
    rows = doc["groups"][0]["rows"]
    wly = next(r for r in rows if r["code"] == "000858.SZ")
    assert isinstance(wly["sector"], dict)
    assert wly["sector"]["code"] == "881173.TI"
    assert wly["sector"]["name"] == "白酒"
    assert wly["sector"]["regime"] == "多"
    assert isinstance(wly["concept"], dict)
    assert wly["concept"]["n"] == "消费复苏"
    assert wly["concept"]["d5"] == pytest.approx(1.25, abs=0.01)
    assert "000858" in doc["board_map"]
    assert "白酒" in doc["board_map"]["000858"]["ind"]
    assert "高端白酒" in doc["board_map"]["000858"]["ind3"]
    assert "白酒" in doc["filter_options"]["sectors"]
    assert all(isinstance(b, dict) and "label" in b and "cls" in b for b in (wly.get("badges") or []))
    assert all(isinstance(s, dict) and "code" in s and "label" in s for s in doc["group_sigs"]["active"])

    # 纯在线字符串兜底也应自动归一为 dict（不再返回纯 str）
    row_fb = md._compute_stock_selection_row(
        "600519.SH",
        "贵州茅台",
        "食品饮料",
        [{"close": 100.0, "high": 101.0, "low": 99.0, "volume": 1000.0},
         {"close": 106.0, "high": 107.0, "low": 100.0, "volume": 2500.0}],
    )
    assert row_fb is not None
    assert row_fb["sector"] == {"code": "", "name": "食品饮料", "regime": ""}
    assert any(b["label"] == "强势" for b in row_fb["badges"])




