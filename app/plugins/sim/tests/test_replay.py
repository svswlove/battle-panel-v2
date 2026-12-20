# -*- coding: utf-8 -*-
"""app/plugins/sim/tests/test_replay.py · 模式三全盘时光机四幕剧、断点急停与 Core 0.4.0 5+1 钩子测试。"""
from __future__ import annotations

import datetime as _dt
import json
import sqlite3
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.core import contract as _contract, paths as _paths
from app.core.contract import SimContext
from app.plugins.sim import replay
from app.plugins.sim.market_data import SimMarketData
from app.plugins.sim.matching import execute_order
from app.plugins.sim.store import SimStore

_TZ_SH = _dt.timezone(_dt.timedelta(hours=8))


class _ReplayCtx:
    def __init__(self, tmp_path: Path, dbs: dict[str, Path], pdirs: dict[str, Path], rdir: Path) -> None:
        self.data_dir = tmp_path / "sim_out"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._dbs = dbs
        self._pdirs = pdirs
        self._rdir = rdir
        self.hooks: dict[str, Any] = {}

    def register_hook(self, name: str, fn: Any) -> None:
        self.hooks[name] = fn

    def db_read(self, name: str) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._dbs[name]))
        conn.row_factory = sqlite3.Row
        return conn

    def parquet_dir(self, name: str) -> Path:
        return self._pdirs[name]

    def json_read(self, name: str) -> Any:
        if name == "stock_names":
            return {"names": {"000858": "五粮液", "300750": "宁德时代"}, "etfs": {}}
        raise FileNotFoundError(name)

    def text_dir(self, name: str) -> Path:
        if name == "daily_review":
            return self._rdir
        raise FileNotFoundError(name)

    def panel_json(self, name: str) -> dict[str, Any]:
        raise FileNotFoundError(name)

    def output_read(self, plugin_id: str, name: str, default: Any = None) -> Any:
        if (plugin_id, name) == ("thermometer", "index_880008_series"):
            return {
                "series": [
                    {"date": "20250121", "close": 1200.0},
                    {"date": "20250122", "close": 1215.0},
                    {"date": "20250123", "close": 1190.0},
                ]
            }
        return default

    def lib(self, name: str) -> Any:
        if name == "amv_regime":
            class _Reg:
                @staticmethod
                def compute_regime(dates: list[str], totals: list[float]) -> dict[str, Any]:
                    n = len(totals)
                    ma = [sum(totals[max(0, i - 9): i + 1]) / min(i + 1, 10) for i in range(n)]
                    pct = [None] + [(totals[i] / totals[i - 1] - 1.0) for i in range(1, n)]
                    st = ["多" if totals[i] >= ma[i] else "空" for i in range(n)]
                    return {"state": st, "ma": ma, "pct": pct, "switches": [{"date": dates[-1], "dir": st[-1]}]}

            return _Reg()
        raise KeyError(name)


def _build_replay_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delitem(_contract._HOOKS, "news.replay_delta", raising=False)
    # 1. track_pool.db
    tp_db = tmp_path / "track_pool.db"
    conn = sqlite3.connect(tp_db)
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL)")
    conn.execute("CREATE TABLE factor (ts_code TEXT, trade_date TEXT, qfq_scale REAL, qfq_offset REAL)")
    conn.execute("CREATE TABLE corp_action (ts_code TEXT, event_date INTEGER, m REAL, c REAL)")
    conn.execute(
        "CREATE TABLE sentiment (trade_date TEXT, ts TEXT, stage TEXT, stage_note TEXT, zt_total REAL, "
        "dt_total REAL, height REAL, lb2plus REAL, up_cnt REAL, down_cnt REAL, reseal_rate REAL, premium REAL)"
    )
    conn.executemany(
        "INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)",
        [
            ("000858.SZ", "20250121", 100.0, 102.0, 99.0, 100.0, 1e6, 1e8),
            ("000858.SZ", "20250122", 100.5, 106.0, 100.0, 105.0, 1.5e6, 1.5e8),
            ("000858.SZ", "20250123", 104.0, 108.0, 103.0, 107.0, 1.2e6, 1.2e8),
        ],
    )
    conn.executemany(
        "INSERT INTO factor VALUES (?,?,?,?)",
        [
            ("000858.SZ", "20250121", 1.0, -2.0),
            ("000858.SZ", "20250122", 1.0, -2.0),
            ("000858.SZ", "20250123", 1.0, 0.0),
        ],
    )
    # 20250123 派息 2.0 元用于跨日 roll_to_date 除权结算验证
    conn.execute("INSERT INTO corp_action VALUES ('000858.SZ', 20250123, 1.0, 2.0)")
    conn.executemany(
        "INSERT INTO sentiment VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            ("20250121", "close", "冰点", "冰点", 25, 18, 3, 4, 1400, 3400, 42.0, -1.2),
            ("20250122", "close", "发酵", "主线发酵", 75, 4, 5, 12, 3600, 1200, 76.0, 2.8),
            ("20250123", "close", "高潮", "高潮", 98, 2, 7, 18, 4100, 800, 82.0, 3.5),
        ],
    )
    conn.commit()
    conn.close()

    # 2. amv_board.db
    amv_db = tmp_path / "amv_board.db"
    conn2 = sqlite3.connect(amv_db)
    conn2.execute("CREATE TABLE daily_total (date TEXT, total REAL)")
    conn2.execute("CREATE TABLE sector_daily (date TEXT, level TEXT, code TEXT, name TEXT, amv REAL, share REAL, rank INTEGER, d1 REAL, d5 REAL, d20 REAL)")
    conn2.execute("CREATE TABLE stock_top (date TEXT, sector_code TEXT, stock_code TEXT, stock_name TEXT, amt REAL, contrib REAL, rank INTEGER)")
    conn2.execute("CREATE TABLE stock_state (stock TEXT, date TEXT, alive REAL, sh REAL)")
    conn2.executemany(
        "INSERT INTO daily_total VALUES (?,?)",
        [("2025-01-21", 100.0), ("2025-01-22", 108.0), ("2025-01-23", 112.0)],
    )
    conn2.execute("INSERT INTO sector_daily VALUES ('2025-01-21','L2','881121.TI','白酒',40.0,0.06,1,0.03,0.05,0.08)")
    conn2.execute("INSERT INTO stock_top VALUES ('2025-01-21','881121.TI','000858','五粮液',5e9,0.02,1)")
    conn2.execute("INSERT INTO stock_state VALUES ('000858','2025-01-21',1.0,3.8e9)")
    conn2.commit()
    conn2.close()

    # 3. news.db（带 20250122 10:15 快讯）
    news_db = tmp_path / "news.db"
    conn3 = sqlite3.connect(news_db)
    conn3.execute("CREATE TABLE news_raw (uid TEXT, trade_date TEXT, source_ts INTEGER, time_text TEXT, title TEXT, stock_codes TEXT)")
    ts_1015 = int(_dt.datetime(2025, 1, 22, 10, 15, 0, tzinfo=_TZ_SH).timestamp())
    conn3.execute("INSERT INTO news_raw VALUES ('n1','20250122',?, '10:15', '五粮液重大利好公告', '000858')", (ts_1015,))
    conn3.commit()
    conn3.close()

    # 4. tdx_5m（20250122 09:45 出现 +4% 异动脉冲触发断点急停！）
    d5m = tmp_path / "tdx_5m"
    d1m = tmp_path / "tdx_1m"
    d5m.mkdir()
    d1m.mkdir()
    t5 = pa.table({
        "trade_date": pa.array([20250122, 20250122, 20250122, 20250122, 20250123], type=pa.int32()),
        "hhmm": pa.array([935, 945, 1030, 1500, 935], type=pa.int32()),
        "open": pa.array([100.5, 100.8, 105.0, 105.2, 104.0], type=pa.float32()),
        "high": pa.array([101.0, 105.5, 106.0, 105.6, 106.0], type=pa.float32()),
        "low": pa.array([100.2, 100.8, 104.5, 104.8, 103.5], type=pa.float32()),
        "close": pa.array([100.8, 105.0, 105.2, 105.0, 105.5], type=pa.float32()),
        "vol_lots": pa.array([3000.0, 8000.0, 5000.0, 4000.0, 3500.0], type=pa.float32()),
        "amount": pa.array([3e7, 8.2e7, 5.2e7, 4.2e7, 3.6e7], type=pa.float32()),
    })
    pq.write_table(t5, d5m / "000858.parquet")

    # 5. daily_review
    rdir = tmp_path / "daily_review"
    rdir.mkdir()
    (rdir / "日复盘 2025-01-22.md").write_text("# 日复盘 2025-01-22\n白酒领涨，情绪发酵！", encoding="utf-8")

    # 6. 模拟 panel JSON 与 panel_history 归档目录
    pdir = tmp_path / "panel_json"
    pdir.mkdir()
    (pdir / "panic_breadth.json").write_text(
        json.dumps({"meta": {}, "series": [{"date": "20250121", "panic": 70}, {"date": "20250122", "panic": 30}, {"date": "20250123", "panic": 15}]}),
        encoding="utf-8",
    )
    (pdir / "index_flow_series_880008.json").write_text(
        json.dumps({"meta": {}, "latest": {"date": "20250123"}, "series": [{"date": "20250121", "main_net_yi": -80}, {"date": "20250122", "main_net_yi": 120}, {"date": "20250123", "main_net_yi": 200}]}),
        encoding="utf-8",
    )
    (pdir / "amv_live_sector_track.json").write_text(
        json.dumps({
            "meta": {},
            "dates": {
                "20250122": [
                    {"ts": "2025-01-22 09:35:00", "all": 0.5, "boards": {}},
                    {"ts": "2025-01-22 14:30:00", "all": 1.8, "boards": {}},
                ],
                "20250123": [{"ts": "2025-01-23 09:35:00", "all": 2.2, "boards": {}}],
            },
        }),
        encoding="utf-8",
    )
    hist_dir = tmp_path / "panel_history"
    (hist_dir / "20250121").mkdir(parents=True)
    (hist_dir / "20250121" / "battle_plan.json").write_text(json.dumps({"plan_date": "20250121", "from_archive": True}), encoding="utf-8")

    monkeypatch.setattr(_paths, "READABLE_PANEL", {
        "panic_breadth": pdir / "panic_breadth.json",
        "index_flow_series_880008": pdir / "index_flow_series_880008.json",
        "amv_live_sector_track": pdir / "amv_live_sector_track.json",
    })
    monkeypatch.setattr(_paths, "PANEL_HISTORY_DIR", hist_dir)

    ctx = _ReplayCtx(tmp_path, {"track_pool.db": tp_db, "amv_board.db": amv_db, "news.db": news_db}, {"tdx_5m": d5m, "tdx_1m": d1m}, rdir)
    return ctx, SimStore(ctx=ctx), SimMarketData(ctx=ctx)


def test_replay_four_act_flow_breakpoints_and_next_day(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, store, md = _build_replay_fixture(tmp_path, monkeypatch)

    # 1. 窗口探测与预设生成
    wp = replay.get_windows_and_presets(md)
    assert wp["windows"]["full_fidelity"]["available"] is True
    assert len(wp["presets"]) >= 1
    assert "concept" in wp["locked_plugins"]

    # 2. 第一幕 start（默认 08:30:00 盘前晨读）
    sess, st = replay.start_campaign(store, md, start_date="20250122", campaign_days=3, watchlist=["000858.SZ"])
    uid = sess["session_id"]
    assert sess["as_of_date"] == "20250122"
    assert sess["as_of_time"] == "08:30:00"
    assert sess["phase"] == "premarket"
    assert sess["reveal"] is False
    assert sess["day_index"] == 1 and sess["campaign_days"] == 3

    # 保存盘前 3 行预判卡
    pm = replay.save_premarket_note(store, md, session_id=uid, lines=["主线看白酒修复", "000858 回踩低吸", "跌破 98 止损"])
    assert "主线看白酒修复" in pm["premarket_note"]["content"]["text"]

    # 3. 推进到 11:30：命中 09:45 的 +4.17% 异动脉冲自动急停！
    step1 = replay.step_campaign(store, md, session_id=uid, target_time="11:30:00")
    assert step1["breakpoint_hit"] is True
    assert step1["session"]["as_of_time"] == "09:45:00"
    assert any(e["kind"] == "impulse" for e in step1["events"])

    # 继续推进到 11:30：命中 10:15 五粮液快讯急停！
    step2 = replay.step_campaign(store, md, session_id=uid, target_time="11:30:00")
    assert step2["breakpoint_hit"] is True
    assert step2["session"]["as_of_time"] == "10:15:00"
    assert any(e["kind"] == "news" for e in step2["events"])

    # 在 10:15 买入 1000 股（当日 T+1 锁定）
    st_now = store.get_universe(uid)
    assert st_now is not None
    ex, _ = execute_order(st_now, {"ts_code": "000858.SZ", "name": "五粮液", "side": "BUY", "qty": 1000, "order_type": "market", "trade_date": "20250122"}, bar={"open": 105.0, "high": 105.5, "low": 104.5, "close": 105.0, "volume": 500000})
    assert ex is not None
    store.append_execution(uid, ex)
    store.save_universe(st_now)
    assert st_now["positions"]["000858.SZ"]["available_qty"] == 0

    # 4. 第四幕 15:00 破壁揭晓
    rev = replay.reveal_campaign(store, md, session_id=uid)
    assert rev["session"]["reveal"] is True
    assert rev["session"]["can_next_day"] is True
    assert "主线看白酒修复" in rev["reveal"]["left_pane"]["premarket_text"]
    assert rev["reveal"]["right_pane"]["daily_review"]["found"] is True
    assert "白酒领涨" in rev["reveal"]["right_pane"]["daily_review"]["content"]

    # 5. 推进至次日 20250123 08:30：T+1 解锁 + 派息 2.0/股入 cash (+2000 元)！
    cash_before = store.get_universe(uid)["cash"]
    nxt = replay.next_day_campaign(store, md, session_id=uid)
    assert nxt["session"]["as_of_date"] == "20250123"
    assert nxt["session"]["as_of_time"] == "08:30:00"
    assert nxt["session"]["reveal"] is False
    assert nxt["session"]["day_index"] == 2
    assert nxt["session"]["positions"][0]["available_qty"] == 1000
    assert nxt["session"]["cash"] == pytest.approx(cash_before + 2000.0, abs=0.05)

    # 6. 停止回放
    stop_res = replay.stop_campaign(store, session_id=uid)
    assert stop_res["stopped_uid"] == uid
    assert replay.get_active_replay(store, md) is None


def test_core_sim_hooks_quotes_panel_json_and_sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, store, md = _build_replay_fixture(tmp_path, monkeypatch)
    hooks = replay.register_sim_hooks(ctx, store, md)
    assert set(hooks) >= {
        "sim.clock_resolve",
        "sim.quotes",
        "sim.panel_json",
        "sim.write_sandbox",
        "sim.kline_intraday_bar",
        "sim.amv_live",
    }

    sess, _ = replay.start_campaign(store, md, start_date="20250122", watchlist=["000858.SZ"])
    uid = sess["session_id"]

    # 1. sim.clock_resolve 支持 dict 与 (headers, query) 双签名
    sc1 = hooks["sim.clock_resolve"]({"session_id": uid, "as_of_time": "10:30:00"})
    assert isinstance(sc1, SimContext) and sc1.mode == "replay" and sc1.as_of_date == "20250122" and sc1.as_of_time == "10:30:00"
    sc2 = hooks["sim.clock_resolve"]({"X-Sim-Session": uid, "X-Sim-Time": "09:45"}, {})
    assert isinstance(sc2, SimContext) and sc2.as_of_time == "09:45:00"

    # 2. sim.quotes：live_snapshot / depth / order_quote / minute_bars / daily_bars
    snap = hooks["sim.quotes"]("live_snapshot", sc1, ["000858.SZ"])
    assert "000858.SZ" in snap["quotes"] and snap["quotes"]["000858.SZ"]["price"] == pytest.approx(105.2, abs=0.05)
    oq = hooks["sim.quotes"]("order_quote", sc1, "000858.SZ")
    assert oq["last"] == pytest.approx(105.2, abs=0.05) and len(oq["bids"]) > 0
    mbars = hooks["sim.quotes"]("minute_bars", sc1, "sz000858")
    assert len(mbars) == 3  # 09:35, 09:45, 10:30，绝不泄露 15:00！
    dbars = hooks["sim.quotes"]("daily_bars", sc1, "sz000858", count=5, adjust="qfq")
    assert len(dbars) == 2 and dbars[-1].close == pytest.approx(105.2, abs=0.05)

    # 3. sim.panel_json：按 <= W_daily (20250121) 切片 + 归档命中 + 未知 _latest Fail-Closed 返回 None
    reg = hooks["sim.panel_json"]("amv_regime_latest", sc1)
    assert reg["date"] == "2025-01-21"
    cap = hooks["sim.panel_json"]("position_cap_latest", sc1)
    assert cap["trade_date"] == "2025-01-21"
    pb = hooks["sim.panel_json"]("panic_breadth", sc1)
    assert [r["date"] for r in pb["series"]] == ["20250121"]
    flow = hooks["sim.panel_json"]("index_flow_series_880008", sc1)
    assert [r["date"] for r in flow["series"]] == ["20250121"]
    trk = hooks["sim.panel_json"]("amv_live_sector_track", sc1)
    assert "20250123" not in trk["dates"]
    assert len(trk["dates"]["20250122"]) == 1  # 仅保留 09:35，过滤掉 14:30！
    bp_arch = hooks["sim.panel_json"]("battle_plan", sc1)
    assert bp_arch["from_archive"] is True
    assert hooks["sim.panel_json"]("risk_badges_latest", sc1) is None
    assert hooks["sim.panel_json"]("amv_mainline_v3_latest", sc1) is None

    # 4. sim.write_sandbox：放行 watchlist / ui_notes / alert_plan / alert_flow / selection_pool / selection_filter，其余拒绝
    wl_res = hooks["sim.write_sandbox"]("panel_write", "watchlist", {"items": [{"kind": "stock", "code": "000858.SZ"}]}, sc1)
    assert wl_res is not None and Path(wl_res).is_file()
    note_res = hooks["sim.write_sandbox"]("state_write", "ui_notes", {"notes": [{"id": "n1", "text": "test"}]}, sc1)
    assert note_res is not None and Path(note_res).is_file()
    assert hooks["sim.state_json"]("ui_notes", sc1)["notes"][0]["id"] == "n1"
    sp_res = hooks["sim.write_sandbox"]("panel_write", "selection_pool", {"current": "2025-01-22", "pools": {}}, sc1)
    assert sp_res is not None and Path(sp_res).is_file()
    sf_res = hooks["sim.write_sandbox"]("panel_write", "selection_filter", {"pools": ["all"]}, sc1)
    assert sf_res is not None and Path(sf_res).is_file()
    assert hooks["sim.write_sandbox"]("panel_write", "battle_plan", {"operations": []}, sc1) is None
    assert hooks["sim.write_sandbox"]("ops_run", "ops_runner", {}, sc1) is None

    # 5. sim.kline_intraday_bar & sim.amv_live（内存合成，不再返回 None）
    kbar = hooks["sim.kline_intraday_bar"]("000858.SZ", sc1)
    assert kbar["today_bar"]["synthesized"] is True and kbar["last_price"] == pytest.approx(105.2, abs=0.05)
    amv_live = hooks["sim.amv_live"](sc1)
    assert isinstance(amv_live, dict) and amv_live["source"] == "sim:replay"


def test_v2_replay_unlock_panel_synthesis_alerts_turbo_and_jump_anomaly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """验证 V2 全盘时光机：解封 alert/selection、内存合成 amv_live/intraday/selection、实时预警、Turbo 写盘节流与跳异动。"""
    import types as _types

    ctx, store, md = _build_replay_fixture(tmp_path, monkeypatch)

    # 注入轻量历史 eltdx 桩以验证 10 大指数 + 880005/880006 2 日 1m 合成
    def _fake_hist_call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
        if fn_name == "bars.get":
            codes = args[0] if isinstance(args[0], list) else [args[0]]
            period = kwargs.get("period", "1d")
            out: dict[str, Any] = {}
            for g in codes:
                if period == "1m":
                    bars = []
                    for d_i, (d_str, base_amt) in enumerate([("2025-01-21", 8e9), ("2025-01-22", 1e10)]):
                        for hm_i, hhmm_s in enumerate(["09:31", "09:35", "09:45", "10:30"]):
                            if g == "sh880005":
                                bars.append(_types.SimpleNamespace(
                                    time=_dt.datetime.strptime(f"{d_str} {hhmm_s}", "%Y-%m-%d %H:%M"),
                                    open=2100.0, high=5300.0, low=120.0, close=3100.0 + hm_i * 50,
                                    volume_lots=0.0, amount=base_amt,
                                ))
                            elif g == "sh880006":
                                bars.append(_types.SimpleNamespace(
                                    time=_dt.datetime.strptime(f"{d_str} {hhmm_s}", "%Y-%m-%d %H:%M"),
                                    open=4.0, high=60.0, low=0.0, close=52.0 + hm_i * 3,
                                    volume_lots=0.0, amount=0.0,
                                ))
                            elif g == "sz000858":
                                continue  # 让 000858.SZ 走本地 tdx_5m 精确测试夹具价格
                            else:
                                px = 3200.0 + d_i * 30.0 + hm_i * 5.0
                                bars.append(_types.SimpleNamespace(
                                    time=_dt.datetime.strptime(f"{d_str} {hhmm_s}", "%Y-%m-%d %H:%M"),
                                    open=px - 2.0, high=px + 3.0, low=px - 3.0, close=px,
                                    volume_lots=10000.0, amount=2e9,
                                ))
                    out[g] = _types.SimpleNamespace(bars=bars)
                else:
                    bars = [
                        _types.SimpleNamespace(
                            time=_dt.datetime(2025, 1, 21),
                            open=2000.0 if g == "sh880005" else 3180.0,
                            high=5300.0 if g == "sh880005" else 3210.0,
                            low=150.0 if g == "sh880005" else 3170.0,
                            close=3150.0 if g == "sh880005" else 3200.0,
                            volume_lots=200000.0, amount=9.5e11,
                        ),
                        _types.SimpleNamespace(
                            time=_dt.datetime(2025, 1, 22),
                            open=1900.0 if g == "sh880005" else 3205.0,
                            high=5300.0 if g == "sh880005" else 3250.0,
                            low=110.0 if g == "sh880005" else 3195.0,
                            close=3290.0 if g == "sh880005" else 3235.0,
                            volume_lots=220000.0, amount=1.1e12,
                        ),
                    ]
                    out[g] = _types.SimpleNamespace(bars=bars)
            return out if isinstance(args[0], list) else out[codes[0]]
        if fn_name == "workdays.trading_days":
            return [_dt.date(2025, 1, 21), _dt.date(2025, 1, 22), _dt.date(2025, 1, 23)]
        return None

    ctx.quotes = _types.SimpleNamespace(hist_call=_fake_hist_call)
    md.mem_cache.trading_days_gap = lambda _d8: 5  # 模拟近 90 交易日内真 1m 路由  # type: ignore[method-assign]
    hooks = replay.register_sim_hooks(ctx, store, md)

    # 1. 解封校验
    assert "alert" in replay.ACTIVE_REPLAY_PLUGINS
    assert "selection" in replay.ACTIVE_REPLAY_PLUGINS
    assert replay.DEFAULT_LOCKED_PLUGINS == ["concept", "valuation", "ops", "daxiao"]

    sess, _ = replay.start_campaign(store, md, start_date="20250122", watchlist=["000858.SZ"])
    uid = sess["session_id"]
    assert "alert" not in sess["locked_plugins"] and "selection" not in sess["locked_plugins"]

    sc_mid = SimContext(mode="replay", session_id=uid, as_of_date="20250122", as_of_time="10:30:00")

    # 2. live_snapshot 修复 phase="intraday" + pct_5m + vol_avg20 + 880005/880006 广度
    snap = hooks["sim.quotes"]("live_snapshot", sc_mid, ["000858.SZ", "880005.SH", "880006.SH"])
    assert snap["phase"] == "intraday"
    assert snap["quotes"]["000858.SZ"]["pct_5m"] is not None
    assert snap["quotes"]["000858.SZ"]["vol_avg20"] is not None
    assert snap["quotes"]["880005.SH"]["price"] == 3250.0
    assert snap["quotes"]["880006.SH"]["price"] == 61.0

    sc_close = SimContext(mode="replay", session_id=uid, as_of_date="20250122", as_of_time="15:00:00")
    assert hooks["sim.quotes"]("live_snapshot", sc_close, ["000858.SZ"])["phase"] == "post_close"

    # 3. sim.panel_json: amv_live / intraday / selection_latest / etf_snapshot_latest / alert_plan_persistent
    amv_live = hooks["sim.panel_json"]("amv_live", sc_mid)
    assert amv_live["stale"] is False and amv_live["all"]["amv_pct"] is not None
    intraday = hooks["sim.panel_json"]("intraday", sc_mid)
    assert len(intraday["market_quotes"]) == 10
    mt = intraday["market_turnover"]
    assert mt["prev_time_source"] == "qmt-1m"
    assert mt["prev_same_time_amount"] > 0 and mt["total_amount"] > 0
    assert len(mt["series_today"]) > 0 and len(mt["series_prev"]) > 0

    sel_stocks = hooks["sim.panel_json"]("selection_latest", sc_mid)
    assert isinstance(sel_stocks, dict) and isinstance(sel_stocks.get("groups"), list)
    sel_etfs = hooks["sim.panel_json"]("etf_snapshot_latest", sc_mid)
    assert isinstance(sel_etfs, dict) and isinstance(sel_etfs.get("rows"), list)

    # 4. 沙箱预警写入（强制 qq=False） + 步进实时评估 + auto_pause 精确急停 + sim.alert_flow_read
    al_doc = {
        "meta": {"channels": {"page": True, "sound": True, "qq": True, "auto_pause": True}},
        "plans": [{
            "dp_id": "AL-PRICE_ABOVE-000858.SZ-104.5",
            "kind": "PRICE_ABOVE",
            "theme": "五粮液突破 104.5",
            "severity": "notify",
            "state": "MONITORING",
            "enabled": True,
            "window": "09:30-15:00",
            "condition": {"logic": "AND", "terms": [
                {"metric": "stock_price", "code": "000858.SZ", "op": ">=", "value": 104.5},
            ]},
        }],
    }
    hooks["sim.write_sandbox"]("panel_write", "alert_plan", al_doc, sc_mid)
    saved_al = hooks["sim.panel_json"]("alert_plan_persistent", sc_mid)
    assert saved_al["meta"]["channels"]["qq"] is False

    # 从 08:30 推到 09:30，再推到 11:00：000858.SZ 在 09:45 高点 105.0 首次 >= 104.5，应精确急停在 09:45！
    replay.step_campaign(store, md, session_id=uid, target_time="09:30:00", ignore_breakpoints=True)
    hit_res = replay.step_campaign(store, md, session_id=uid, target_time="11:00:00", ignore_breakpoints=True)
    assert hit_res["breakpoint_hit"] is True
    assert hit_res["session"]["as_of_time"] == "09:45:00"
    assert len(hit_res["triggered_alerts"]) == 1
    assert hit_res["triggered_alerts"][0]["dp_id"] == "AL-PRICE_ABOVE-000858.SZ-104.5"

    after_al = hooks["sim.panel_json"]("alert_plan_persistent", sc_mid)
    assert after_al["plans"][0]["state"] == "HIT"
    flow_rows = hooks["sim.alert_flow_read"](sc_mid, n=20)
    assert len(flow_rows) >= 1 and flow_rows[0]["to"] == "HIT"

    # 5. Turbo fast=True 节流写盘 + flush_campaign
    st_file = store.universe_dir(uid) / "state.json"
    mtime_before = st_file.stat().st_mtime_ns
    t1 = replay.step_campaign(store, md, session_id=uid, delta_min=1, ignore_breakpoints=True, fast=True)
    assert t1["persisted"] is False
    assert t1["session"]["as_of_time"] == "09:46:00"
    assert st_file.stat().st_mtime_ns == mtime_before  # 未落盘，但内存态最新！
    assert replay.get_active_replay(store, md, session_id=uid)["as_of_time"] == "09:46:00"

    fl = replay.flush_campaign(store, md, session_id=uid)
    assert fl["flushed"] is True
    assert store.get_universe(uid)["sim_time"] == "09:46:00"

    # 6. 节段跳转（13:00）+ ⚡ 跳下一次异动
    jmp_s = replay.step_campaign(store, md, session_id=uid, step="13:00", ignore_breakpoints=True)
    assert jmp_s["session"]["as_of_time"] == "13:00:00"

    # 回到 09:30 测试跳异动（09:45 涨幅 104.5/100.8 = +3.67% 触发异动）
    st_reset = store.get_universe(uid)
    st_reset["sim_time"] = "09:30:00"
    store.save_universe(st_reset)
    anom = replay.jump_anomaly_campaign(store, md, session_id=uid)
    assert anom["found"] is True and anom["anomaly"]["time"] == "09:45"
    assert anom["session"]["as_of_time"] == "09:45:00"

    # 7. stop_campaign 同步清空 mem_cache
    replay.stop_campaign(store, session_id=uid, md=md)
    assert uid not in md.mem_cache._sessions


def test_v3_replay_panic_live_auction_step_matching_breakpoint_and_lunch_clamp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """验证 V3 时光机：sim.panic_live（盘前/盘中2维&1维/收盘3维/分时冰点曲线/无percentile_rank兼容）、竞价透传、防倒流步进撮合、+1m断点<=与午休钳位。"""
    import types as _types

    ctx, store, md = _build_replay_fixture(tmp_path, monkeypatch)

    # 构造 40 日历史 panic_breadth 序列（严格 < 20261211，供 250 日滚动分位且满足 MIN_SAMPLE=30）
    hist_rows: list[dict[str, Any]] = []
    d_cursor = _dt.date(2026, 10, 1)
    for idx in range(40):
        while d_cursor.weekday() >= 5:
            d_cursor += _dt.timedelta(days=1)
        d8_h = d_cursor.strftime("%Y%m%d")
        up_p = 15.0 + idx * 2.0  # 15% .. 93%
        ld_p = max(0.0, 2.0 - idx * 0.04)
        med_p = -3.0 + idx * 0.15
        hist_rows.append({
            "date": d8_h,
            "up": int(5500 * up_p / 100.0),
            "down": int(5500 * (100.0 - up_p) / 100.0),
            "up_pct": round(up_p, 4),
            "limit_down": int(5500 * ld_p / 100.0),
            "limit_down_pct": round(ld_p, 4),
            "limit_up": 30 + idx,
            "median_pct": round(med_p, 4),
            "amount": 1.5e12,
            "amount_ratio": round(0.8 + (idx % 5) * 0.1, 4),
            "panic": round(20.0 + idx * 1.5, 2),
            "state": "正常",
        })
        d_cursor += _dt.timedelta(days=1)

    stored_today = {
        "date": "20261211",
        "up": 2924,
        "down": 2479,
        "up_pct": 54.1181,
        "limit_down": 12,
        "limit_down_pct": 0.2221,
        "limit_up": 61,
        "median_pct": 0.1713,
        "amount": 1.7142e12,
        "amount_kind": "actual",
        "amount_prev": 1.5e12,
        "amount_ratio": 1.1428,
        "q_limit_down": 20.0,
        "q_limit_down_count": 18.0,
        "q_limit_up": 60.0,
        "q_up": 55.0,
        "q_median": 52.0,
        "q_amount": None,
        "panic": 59.33,
        "state": "正常",
    }

    # 模拟 ctx.lib("panic_breadth") 受限导出（故意不暴露 percentile_rank，且 score_row 遇 None 抛 TypeError！）
    class _LimitedLegacy:
        WINDOW = 250
        MIN_SAMPLE = 30

        @staticmethod
        def score_row(_hist: Any, raw: dict[str, Any], **_kw: Any) -> dict[str, Any]:
            if raw.get("limit_down_pct") is None:
                raise TypeError("'<' not supported between instances of 'float' and 'NoneType'")
            return {"panic": 50.0, "state": "正常"}

        @staticmethod
        def panic_score(q_ld: float | None, q_up: float | None, q_med: float | None, q_amt: float | None = None) -> float | None:
            parts: list[float] = []
            if q_ld is not None:
                parts.append(float(q_ld))
            if q_up is not None:
                parts.append(100.0 - float(q_up))
            if q_med is not None:
                parts.append(100.0 - float(q_med))
            return round(100.0 - sum(parts) / len(parts), 2) if parts else None

        @staticmethod
        def state_of(val: float | None) -> str | None:
            if val is None:
                return None
            for edge, lbl in ((10, "极冰"), (25, "冰点"), (75, "正常"), (90, "乐观")):
                if val < edge:
                    return lbl
            return "过热"

    mode_flag = {"tier": "A"}

    def _fake_hist_call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
        if fn_name == "auctions.series":
            return _types.SimpleNamespace(points=[
                _types.SimpleNamespace(time_label="09:15:00", price=100.2, matched_volume=500.0, unmatched_volume=100.0, unmatched_direction_raw=1),
                _types.SimpleNamespace(time_label="09:20:00", price=100.5, matched_volume=800.0, unmatched_volume=50.0, unmatched_direction_raw=-1),
                _types.SimpleNamespace(time_label="09:24:59", price=100.6, matched_volume=1200.0, unmatched_volume=0.0, unmatched_direction_raw=0),
                _types.SimpleNamespace(time_label="14:59:00", price=105.0, matched_volume=999.0, unmatched_volume=0.0, unmatched_direction_raw=0),
            ])
        if fn_name == "bars.get":
            codes = args[0] if isinstance(args[0], list) else [args[0]]
            period = kwargs.get("period", "1d")
            out: dict[str, Any] = {}
            for g in codes:
                if period == "1m" and mode_flag["tier"] == "A":
                    if g == "sh880005":
                        out[g] = _types.SimpleNamespace(bars=[
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 9, 31), open=4800.0, high=5583.0, low=80.0, close=600.0, volume_lots=0.0, amount=4e11),
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 10, 30), open=550.0, high=600.0, low=50.0, close=500.0, volume_lots=0.0, amount=4e11),
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 14, 59), open=2924.0, high=2924.0, low=2924.0, close=2924.0, volume_lots=0.0, amount=9e11),
                        ])
                    elif g == "sh880006":
                        out[g] = _types.SimpleNamespace(bars=[
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 9, 31), open=20.0, high=30.0, low=10.0, close=25.0, volume_lots=0.0, amount=0.0),
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 10, 30), open=25.0, high=32.0, low=20.0, close=28.0, volume_lots=0.0, amount=0.0),
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 14, 59), open=60.0, high=62.0, low=59.0, close=61.0, volume_lots=0.0, amount=0.0),
                        ])
                    elif g == "sh880009":
                        out[g] = _types.SimpleNamespace(bars=[
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 9, 31), open=960.0, high=962.0, low=955.0, close=958.0, volume_lots=0.0, amount=0.0),
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 10, 30), open=958.0, high=959.0, low=948.0, close=950.0, volume_lots=0.0, amount=0.0),
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11, 14, 59), open=1001.0, high=1002.0, low=1000.5, close=1001.72, volume_lots=0.0, amount=0.0),
                        ])
                elif period == "day":
                    if g == "sh880005":
                        out[g] = _types.SimpleNamespace(bars=[
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11), open=2479.0, high=5583.0, low=180.0, close=2924.0, volume_lots=0.0, amount=1.72e12),
                        ])
                    elif g == "sh880006":
                        out[g] = _types.SimpleNamespace(bars=[
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11), open=12.0, high=65.0, low=12.0, close=61.0, volume_lots=0.0, amount=0.0),
                        ])
                    elif g == "sh880009":
                        out[g] = _types.SimpleNamespace(bars=[
                            _types.SimpleNamespace(time=_dt.datetime(2026, 12, 11), open=1000.0, high=1005.0, low=998.0, close=1001.72, volume_lots=0.0, amount=0.0),
                        ])
            return out if isinstance(args[0], list) else out.get(codes[0])
        if fn_name == "minutes.history":
            codes = args[0] if isinstance(args[0], list) else [args[0]]
            out = {}
            for g in codes:
                if g == "sh880009" and mode_flag["tier"] != "C":
                    out[g] = _types.SimpleNamespace(prev_close=1000.0, points=[
                        _types.SimpleNamespace(time_label="09:31", price=955.0, volume=100.0),
                    ])
                elif g == "sh880005" and mode_flag["tier"] in ("B", "C"):
                    out[g] = _types.SimpleNamespace(prev_close=2790.0, points=[
                        _types.SimpleNamespace(time_label="09:31", price=600.0, volume=40000000.0),
                    ])
                elif g == "sh880006" and mode_flag["tier"] in ("B", "C"):
                    out[g] = _types.SimpleNamespace(prev_close=30.0, points=[
                        _types.SimpleNamespace(time_label="09:31", price=25.0, volume=0.0),
                    ])
            return out if isinstance(args[0], list) else out.get(codes[0])
        return None

    ctx.quotes = _types.SimpleNamespace(hist_call=_fake_hist_call)
    md.mem_cache.trading_days_gap = lambda _d8: 3  # type: ignore[method-assign]
    hooks = replay.register_sim_hooks(ctx, store, md)
    assert "sim.panic_live" in hooks

    # 1. sim.kline_intraday_bar 竞价透传与防未来截断
    sc_pre = SimContext(mode="replay", session_id="s_p1", as_of_date="20250122", as_of_time="09:14:00")
    assert hooks["sim.kline_intraday_bar"]("000858.SZ", sc_pre)["auction"] == []
    sc_auc = SimContext(mode="replay", session_id="s_p1", as_of_date="20250122", as_of_time="09:20:00")
    auc_mid = hooks["sim.kline_intraday_bar"]("000858.SZ", sc_auc)["auction"]
    assert [a["t"] for a in auc_mid] == ["20250122 09:15:00", "20250122 09:20:00"]
    sc_open = SimContext(mode="replay", session_id="s_p1", as_of_date="20250122", as_of_time="10:30:00")
    auc_all = hooks["sim.kline_intraday_bar"]("000858.SZ", sc_open)["auction"]
    assert len(auc_all) == 3 and all("09:15:00" <= a["t"][-8:] <= "09:25:59" for a in auc_all)

    # 2. sim.panic_live：盘前 (<09:30) 返回严格 <d8 昨日收盘行，intraday_series=[]
    req_keys = {"ok", "value", "state", "mode", "trade_date", "asof", "window", "source", "stage", "items", "series", "intraday_series"}
    sc_p_pre = SimContext(mode="replay", session_id="s_pl_a", as_of_date="20261211", as_of_time="08:30:00")
    p_pre = hooks["sim.panic_live"]({"series": hist_rows + [stored_today]}, {"date": "20261210", "label": "分歧"}, _LimitedLegacy, sc_p_pre)
    assert req_keys <= set(p_pre)
    assert p_pre["ok"] is True and p_pre["mode"] == "closed" and p_pre["intraday_series"] == []
    assert p_pre["trade_date"] == hist_rows[-1]["date"]

    # 3. sim.panic_live：盘中 10:30 Tier A（2维 q_ld=None，绝不假填 0，极冰 <25 触发放量确认！）
    sc_p_mid = SimContext(mode="replay", session_id="s_pl_a", as_of_date="20261211", as_of_time="10:30:00")
    p_mid = hooks["sim.panic_live"]({"series": hist_rows}, {"date": "20261210", "label": "退潮"}, _LimitedLegacy, sc_p_mid)
    assert req_keys <= set(p_mid)
    assert p_mid["ok"] is True and p_mid["mode"] == "live" and p_mid["live"] is True
    assert p_mid["trade_date"] == "20261211"
    assert p_mid["value"] is not None and p_mid["value"] < 10.0 and p_mid["state"] == "极冰"
    assert p_mid["items"][0]["value"] is None and p_mid["items"][0]["count"] is None  # 绝不假填 limit_down=0！
    assert p_mid["items"][3]["confirm"] == "放量确认"  # 0.8万亿 / 0.25进度 = 3.2万亿 / 1.5万亿 > 1.0
    assert [pt["t"] for pt in p_mid["intraday_series"]] == ["09:31", "10:30"]
    assert all(pt["limit_down"] is None and pt["limit_down_pct"] is None for pt in p_mid["intraday_series"])

    # 4. sim.panic_live：收盘 >=15:00 有落盘行时取精确 3 维落盘行 + 完整分时曲线
    sc_p_cls = SimContext(mode="replay", session_id="s_pl_a", as_of_date="20261211", as_of_time="15:00:00")
    p_cls_stored = hooks["sim.panic_live"]({"series": hist_rows + [stored_today]}, None, _LimitedLegacy, sc_p_cls)
    assert p_cls_stored["mode"] == "close" and p_cls_stored["value"] == 59.33
    assert p_cls_stored["items"][0]["count"] == 12
    assert len(p_cls_stored["intraday_series"]) == 3

    # 5. sim.panic_live：收盘 >=15:00 缺落盘行时用日线 880005/06/09 补算精确 3 维（含跌停=12）
    p_cls_day = hooks["sim.panic_live"]({"series": hist_rows}, None, _LimitedLegacy, sc_p_cls)
    assert p_cls_day["mode"] == "close" and p_cls_day["source"] == "sim:eltdx-day(3d)"
    assert p_cls_day["items"][0]["count"] == 12
    assert p_cls_day["items"][2]["value"] == pytest.approx(0.172, abs=0.01)  # 1001.72/1000-1 精准躲过重置坑！

    # 6. sim.panic_live：Tier C 降级（无 880009 时降级 1 维 q_up，source=sim:eltdx-1m(1d-up)）
    mode_flag["tier"] = "C"
    md.mem_cache.trading_days_gap = lambda _d8: 150  # type: ignore[method-assign]
    p_tier_c = hooks["sim.panic_live"](
        {"series": hist_rows},
        None,
        _LimitedLegacy,
        SimContext(mode="replay", session_id="s_pl_c", as_of_date="20261211", as_of_time="10:30:00"),
    )
    assert p_tier_c["ok"] is True and p_tier_c["source"] == "sim:eltdx-1m(1d-up)"
    assert len(p_tier_c["intraday_series"]) == 1 and p_tier_c["intraday_series"][0]["median_pct"] is None

    # 7. P1 #9 (+1m 步进异动断点 bp_hm <= planned_hm 必须急停) + P1 #10 (午休钳位 + 禁止倒退) + P0 #1 (挂单与条件单绝不倒流撮合)
    sess, _ = replay.start_campaign(store, md, start_date="20250122", watchlist=["000858.SZ"])
    uid = sess["session_id"]
    # 推进至 09:44（忽略断点），再 +1m 至 09:45（000858 在 09:45 有 +4.17% 脉冲）：bp_hm==planned_hm 必须触发急停！
    replay.step_campaign(store, md, session_id=uid, target_time="09:44:00", ignore_breakpoints=True)
    hit_1m = replay.step_campaign(store, md, session_id=uid, delta_min=1, ignore_breakpoints=False)
    assert hit_1m["breakpoint_hit"] is True
    assert hit_1m["session"]["as_of_time"] == "09:45:00"

    # 推进至 10:30（现价 105.2，但 09:35 曾有低点 100.2）：挂 101.0 限价买单与 101.0 止损条件单
    replay.step_campaign(store, md, session_id=uid, target_time="10:30:00", ignore_breakpoints=True)
    st_r = store.get_universe(uid)
    assert st_r is not None
    st_r["pending_orders"].append({
        "order_id": "po_nodrift",
        "ts_code": "000858.SZ",
        "name": "五粮液",
        "side": "BUY",
        "qty": 100,
        "filled_qty": 0,
        "price": 101.0,
        "order_type": "limit",
        "trade_date": "20250122",
        "tif": "DAY",
    })
    st_r["positions"]["000858.SZ"] = {
        "ts_code": "000858.SZ",
        "name": "五粮液",
        "qty": 200,
        "available_qty": 200,
        "frozen_qty": 0,
        "avg_cost": 100.0,
        "last_price": 105.2,
        "market_value": 21040.0,
        "lots": [{"buy_date": "20250121", "qty": 200, "cost_price": 100.0}],
    }
    st_r["cond_orders"].append({
        "cond_id": "co_nodrift",
        "ts_code": "000858.SZ",
        "type": "stop_loss",
        "side": "SELL",
        "qty": 200,
        "trigger_price": 101.0,
        "status": "ACTIVE",
    })
    store.save_universe(st_r)

    # 步进至 12:00 -> 午休钳位至 11:30，且 (10:30, 11:30] 无触及 101.0 的 bar -> 限价单与止损单绝不被 09:35 低点倒流成交！
    step_noon = replay.step_campaign(store, md, session_id=uid, target_time="12:00:00", ignore_breakpoints=True)
    assert step_noon["session"]["as_of_time"] == "11:30:00"
    st_after = store.get_universe(uid)
    assert st_after is not None
    assert len(st_after["pending_orders"]) == 1
    assert st_after["cond_orders"][0]["status"] == "ACTIVE"

    # 从 11:30 再跳 12:15 -> 午休钳位至 13:00；再跳 09:40 -> 禁止倒流停在 13:00
    step_pm = replay.step_campaign(store, md, session_id=uid, target_time="12:15:00", ignore_breakpoints=True)
    assert step_pm["session"]["as_of_time"] == "13:00:00"
    step_back = replay.step_campaign(store, md, session_id=uid, target_time="09:40:00", ignore_breakpoints=True)
    assert step_back["session"]["as_of_time"] == "13:00:00"


