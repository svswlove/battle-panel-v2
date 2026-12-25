# -*- coding: utf-8 -*-
"""Task C 回归测试：sim 回放交易日历、完赛只读锁、盘后增量复盘防泄漏、写实五档/板块合成与卖后5日窗口过滤。"""
from __future__ import annotations

import datetime as _dt
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import paths as _paths, sim_clock
from app.core.contract import SimContext
from app.plugins.sim import analytics, backend as sim_backend, dojo, paper_bridge, replay, replay_amv
from app.plugins.sim.market_data import SimMarketData, build_instant_exec_bar
from app.plugins.sim.matching import build_spot_bar_from_pack
from app.plugins.sim.store import SimStore

_TZ_SH = _dt.timezone(_dt.timedelta(hours=8))


class _TaskCCtx:
    def __init__(self, root: Path, dbs: dict[str, Path], pdirs: dict[str, Path], review_dir: Path) -> None:
        self.sim_data_dir = root / "sim_data"
        self._dbs = dbs
        self._pdirs = pdirs
        self._review_dir = review_dir
        self._hooks: dict[str, Any] = {}
        self.quotes = None
        self.trade_clock = None

    def db_read(self, name: str) -> sqlite3.Connection:
        p = self._dbs[name]
        return sqlite3.connect(f"file:{p}?mode=ro", uri=True)

    def parquet_dir(self, name: str) -> Path | None:
        return self._pdirs.get(name)

    def text_dir(self, name: str) -> Path | None:
        return self._review_dir if name == "daily_review" else None

    def register_hook(self, name: str, fn: Any) -> None:
        self._hooks[name] = fn


def _write_1m_parquet(d1m: Path, ts_code: str, rows: list[tuple[int, int, float, float, float, float, float]]) -> None:
    tbl = pa.table({
        "trade_date": pa.array([r[0] for r in rows], type=pa.int32()),
        "hhmm": pa.array([r[1] for r in rows], type=pa.int32()),
        "open": pa.array([r[2] for r in rows], type=pa.float32()),
        "high": pa.array([r[3] for r in rows], type=pa.float32()),
        "low": pa.array([r[4] for r in rows], type=pa.float32()),
        "close": pa.array([r[5] for r in rows], type=pa.float32()),
        "vol_lots": pa.array([r[6] for r in rows], type=pa.float32()),
        "amount": pa.array([r[5] * r[6] * 100.0 for r in rows], type=pa.float32()),
    })
    pq.write_table(tbl, d1m / f"{ts_code}.parquet")


def _build_oct_holiday_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[_TaskCCtx, SimStore, SimMarketData, TestClient]:
    """构建含 2026-09-30 -> 国庆休市(10-01..10-07) -> 2026-10-08 / 10-09 / 10-12 / 10-13 真实日历夹具。"""
    tp_db = tmp_path / "track_pool.db"
    conn = sqlite3.connect(tp_db)
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL)")
    conn.execute("CREATE TABLE factor (ts_code TEXT, trade_date TEXT, qfq_scale REAL, qfq_offset REAL)")
    conn.execute("CREATE TABLE corp_action (ts_code TEXT, event_date INTEGER, m REAL, c REAL)")
    conn.execute("CREATE TABLE sentiment (trade_date TEXT, ts TEXT, stage TEXT, raw_stage TEXT, score REAL, zt_total INT, dt_total INT, height INT, up_cnt INT, down_cnt INT, up_ratio REAL, amount_yi REAL)")
    conn.execute("CREATE TABLE float_anchor (ts_code TEXT PRIMARY KEY, float_shares REAL, total_shares REAL, checked_at TEXT)")
    conn.execute("CREATE TABLE float_shares_events (ts_code TEXT, eff_date TEXT, category INT, category_name TEXT, prev_float REAL, prev_total REAL, float_shares REAL, total_shares REAL)")
    trading_days = ["20260929", "20260930", "20261008", "20261009", "20261012", "20261013"]
    for idx, td in enumerate(trading_days):
        px = 20.0 + idx * 0.5
        conn.execute("INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)", ("000858.SZ", td, px - 0.2, px + 0.4, px - 0.3, px, 2000000.0, px * 2000000.0))
        conn.execute("INSERT INTO sentiment VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (td, "close", "修复", "修复", 62.0, 45, 3, 5, 3200, 1600, 66.0, 9500.0))
    # 300750.SZ 仅在 20260930 有昨收，20261008 无当日分钟与当日日线（模拟停牌/无当日行情）
    conn.execute("INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)", ("300750.SZ", "20260930", 198.0, 202.0, 197.0, 200.0, 1500000.0, 3.0e8))
    # 000858.SZ 不放进 amv_board.db::stock_state，专门测试 track_pool.db::float_anchor PIT 回退计算换手率
    conn.execute("INSERT INTO float_anchor VALUES ('000858.SZ', 3800000000.0, 3880000000.0, '20260910 00:28')")
    conn.commit()
    conn.close()

    amv_db = tmp_path / "amv_board.db"
    conn2 = sqlite3.connect(amv_db)
    conn2.execute("CREATE TABLE daily_total (date TEXT, total REAL)")
    conn2.execute("CREATE TABLE sector_daily (date TEXT, level TEXT, code TEXT, name TEXT, amv REAL, share REAL, rank INT, d1 REAL, d5 REAL, d20 REAL)")
    conn2.execute("CREATE TABLE stock_top (date TEXT, sector_code TEXT, stock_code TEXT, stock_name TEXT, amt REAL, contrib REAL, rank INT)")
    conn2.execute("CREATE TABLE stock_state (stock TEXT, date TEXT, alive REAL, sh REAL)")
    conn2.executemany(
        "INSERT INTO daily_total VALUES (?,?)",
        [("2026-09-29", 100.0), ("2026-09-30", 102.0), ("2026-10-08", 110.0), ("2026-10-09", 109.0), ("2026-10-12", 112.0), ("2026-10-13", 114.0)],
    )
    conn2.execute("INSERT INTO sector_daily VALUES ('2026-09-30','L2','881121.TI','白酒',40.0,0.06,1,0.02,0.04,0.08)")
    conn2.execute("INSERT INTO stock_top VALUES ('2026-09-30','881121.TI','000858','五粮液',5e8,0.02,1)")
    conn2.commit()
    conn2.close()

    d1m, d5m, rdir, pdir = tmp_path / "tdx_1m", tmp_path / "tdx_5m", tmp_path / "reviews", tmp_path / "panel_json"
    for d in (d1m, d5m, rdir, pdir):
        d.mkdir()
    _write_1m_parquet(
        d1m,
        "000858.SZ",
        [
            (20261008, 931, 20.80, 21.10, 20.75, 21.00, 4200.0),
            (20261008, 945, 21.00, 21.30, 20.95, 21.20, 3600.0),
            (20261008, 1030, 21.20, 21.50, 21.10, 21.40, 5100.0),
            (20261008, 1500, 21.40, 21.55, 21.30, 21.50, 4000.0),
            (20261012, 931, 22.10, 22.40, 22.00, 22.30, 3500.0),
            (20261012, 1500, 22.30, 22.60, 22.20, 22.50, 4800.0),
        ],
    )
    monkeypatch.setattr(_paths, "READABLE_PANEL", {})
    monkeypatch.setattr(_paths, "PANEL_HISTORY_DIR", tmp_path / "panel_history")

    ctx = _TaskCCtx(tmp_path, {"track_pool.db": tp_db, "amv_board.db": amv_db}, {"tdx_1m": d1m, "tdx_5m": d5m}, rdir)
    app = FastAPI()
    app.include_router(sim_backend.register(ctx), prefix="/api/p/sim")
    store = SimStore(ctx=ctx)
    md = SimMarketData(ctx=ctx)
    return ctx, store, md, TestClient(app)


# ============================================================ C-1: 交易日历门禁与禁按昨收假撮合


def test_c1_holiday_start_date_autoroll_strict_reject_and_no_prev_close_fill(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, store, md, client = _build_oct_holiday_env(tmp_path, monkeypatch)

    # 1. strict_date=True 遇国庆休市日 20261006 -> 400 non_trading_day + next_trading_day=20261008
    r_strict = client.post("/api/p/sim/replay/start", json={"start_date": "20261006", "strict_date": True, "watchlist": ["000858.SZ"]})
    assert r_strict.status_code == 400
    det = r_strict.json()["detail"]
    assert det["error_code"] == "non_trading_day"
    assert det["next_trading_day"] == "20261008"

    # 2. 默认 strict_date=False -> 自动顺延对齐至 20261008，附带 auto_rolled_from 与清晰 notice
    r_roll = client.post("/api/p/sim/replay/start", json={"start_date": "20261006", "campaign_days": 3, "watchlist": ["000858.SZ", "300750.SZ"]})
    assert r_roll.status_code == 200
    sess = r_roll.json()["session"]
    uid = sess["session_id"]
    assert sess["trade_date"] == "20261008"
    assert sess["auto_rolled_from"] == "20261006"
    assert "原起始日 2026-10-06 为休市日，已自动对齐至下一交易日 2026-10-08" in sess["notice"]

    # 3. 预设与道场抽样只产生真实交易日（即使 sentiment 混入非交易日脏数据也绝不采样）
    conn_dirty = sqlite3.connect(ctx._dbs["track_pool.db"])
    conn_dirty.execute("INSERT INTO sentiment VALUES ('20261006','close','冰点','冰点',20,10,50,2,500,4500,10.0,1000.0)")
    conn_dirty.commit()
    conn_dirty.close()
    win_presets = client.get("/api/p/sim/replay/windows").json()
    for p in win_presets["presets"]:
        assert p["start_date"] != "20261006"
        assert _dt.datetime.strptime(p["start_date"], "%Y%m%d").date().weekday() < 5
    import random as _rnd
    for d8_cand, _, _ in dojo._pick_dates_for_scenario(md, "ice_rebound", _rnd.Random(42), min_forward=1):
        assert d8_cand != "20261006"

    # 4. 真实交易日 20261008 10:30，对无当日任何行情（仅 20260930 昨收 200.0 占位）的 300750.SZ 下单：严禁按昨收 FILLED！
    assert client.post("/api/p/sim/replay/step", json={"session_id": uid, "target_time": "10:30:00", "ignore_breakpoints": True}).status_code == 200
    pack_no_today = md.get_bars_with_intraday_synthesis("300750.SZ", "20261008", "10:30:00", limit=5, adjust="qfq_at_asof", session_id=uid)
    assert pack_no_today["today_bar"] is None and pack_no_today["prev_close"] == 200.0
    assert build_spot_bar_from_pack(pack_no_today, "10:30:00", prev_close=200.0, ts_code="300750.SZ") is None
    assert build_instant_exec_bar(pack_no_today, "10:30:00") is None

    r_mkt_no_quote = client.post(f"/api/p/sim/universe/{uid}/order", json={"ts_code": "300750.SZ", "side": "BUY", "qty": 100, "order_type": "market", "force_override": True})
    assert r_mkt_no_quote.status_code == 200
    assert r_mkt_no_quote.json()["status"] == "REJECTED"
    assert r_mkt_no_quote.json()["execution"] is None

    r_lim_no_quote = client.post(f"/api/p/sim/universe/{uid}/order", json={"ts_code": "300750.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 205.0, "force_override": True})
    assert r_lim_no_quote.status_code == 200
    assert r_lim_no_quote.json()["status"] == "PENDING"
    assert r_lim_no_quote.json()["execution"] is None

    # 5. 若历史脏宇宙 trade_date 落在休市日 20261006：严禁步进、严禁按昨收 FILLED（限价与市价一律拒单）
    hol_st = store.create_universe("休市脏宇宙", mode="tm_campaign", trade_date="20261006", sim_time="10:45:00", meta={"replay": {"start_date": "20261006", "campaign_days": 3, "day_index": 1}}, set_active=False)
    huid = hol_st["uid"]
    r_hol_step = client.post("/api/p/sim/replay/step", json={"session_id": huid, "delta_min": 5})
    assert r_hol_step.status_code == 400 and r_hol_step.json()["detail"]["error_code"] == "non_trading_day"

    r_hol_ord = client.post(f"/api/p/sim/universe/{huid}/order", json={"ts_code": "000858.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 21.0, "force_override": True})
    assert r_hol_ord.status_code == 200
    assert r_hol_ord.json()["status"] == "REJECTED"
    assert r_hol_ord.json()["match"]["code"] == "NON_TRADING_DAY"
    assert store.load_executions(huid) == []


# ============================================================ C-2: 完赛/已 stop 会话只读封锁与幂等 stop


def test_c2_stopped_campaign_readonly_lock_409_and_idempotent_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, store, md, client = _build_oct_holiday_env(tmp_path, monkeypatch)

    r_start = client.post("/api/p/sim/replay/start", json={"start_date": "20261008", "campaign_days": 2, "watchlist": ["000858.SZ"]})
    assert r_start.status_code == 200
    uid = r_start.json()["session"]["session_id"]
    assert client.post("/api/p/sim/replay/step", json={"session_id": uid, "target_time": "10:30:00", "ignore_breakpoints": True}).status_code == 200

    # 首次 stop 写入完赛标记；重复 stop 幂等极速返回
    s1 = client.post("/api/p/sim/replay/stop", json={"session_id": uid}).json()
    assert s1["stopped_uid"] == uid and s1["finished"] is True and s1["already_stopped"] is False
    t0 = time.perf_counter()
    s2 = client.post("/api/p/sim/replay/stop", json={"session_id": uid}).json()
    assert (time.perf_counter() - t0) < 0.5
    assert s2["stopped_uid"] == uid and s2["finished"] is True and s2["already_stopped"] is True
    assert client.get("/api/p/sim/replay/active", params={"session_id": uid}).json()["active"] is False

    # 所有步进与下单写入口均返回 409 campaign_finished
    for ep, payload in (
        ("/api/p/sim/replay/step", {"session_id": uid, "delta_min": 5}),
        ("/api/p/sim/replay/jump_anomaly", {"session_id": uid}),
        ("/api/p/sim/replay/reveal", {"session_id": uid}),
        ("/api/p/sim/replay/next_day", {"session_id": uid}),
        ("/api/p/sim/replay/flush", {"session_id": uid}),
        ("/api/p/sim/replay/premarket_note", {"session_id": uid, "note": "不应写入"}),
        ("/api/p/sim/replay/watchlist", {"session_id": uid, "action": "add", "ts_code": "300750.SZ"}),
        (f"/api/p/sim/universe/{uid}/order", {"ts_code": "000858.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 21.5, "force_override": True}),
        (f"/api/p/sim/universe/{uid}/cond_order", {"ts_code": "000858.SZ", "type": "breakout_buy", "side": "BUY", "qty": 100, "trigger_price": 22.0}),
        (f"/api/p/sim/universe/{uid}/pass", {"note": "已完赛"}),
        (f"/api/p/sim/universe/{uid}/reset", {}),
    ):
        resp = client.post(ep, json=payload)
        assert resp.status_code == 409, (ep, resp.status_code, resp.text)

    # paper_bridge 下单适配器同样返回 409 campaign_finished
    with sim_clock.use_sim_context(SimContext(mode="replay", session_id=uid, as_of_date="20261008", as_of_time="10:30:00")):
        adp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=uid, is_replay_mode=True)
        with pytest.raises(paper_bridge.SimPaperOrderError) as exc_info:
            adp.place("000858.SZ", "buy", 100, price=21.5, order_type="limit")
        assert exc_info.value.status_code == 409 and exc_info.value.code == "campaign_finished"

    # 沙盒写被拒绝，但历史详情与战报只读查询正常可用
    sc_fin = ctx._hooks["sim.clock_resolve"]({"session_id": uid})
    assert sc_fin is not None and sc_fin.as_of_time == "10:30:00"
    assert ctx._hooks["sim.write_sandbox"]("panel_write", "watchlist", {"items": []}, sc_fin) is None
    assert client.get(f"/api/p/sim/universe/{uid}").status_code == 200
    assert client.get("/api/p/sim/analytics/overview", params={"uid": uid}).status_code == 200


# ============================================================ C-3: 同日 15:00 日复盘「收盘定格 / 盘后增量」防泄漏


def test_c3_daily_review_post_close_increment_and_1600_freeze_pit_filter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, store, md, client = _build_oct_holiday_env(tmp_path, monkeypatch)
    rev_file = ctx._review_dir / "日复盘 2026-10-12.md"
    rev_file.write_text(
        "# 日复盘 2026-10-12\n\n"
        "> 数据口径：`tick_feed 收盘定格 16:00:25` ｜ 盘后增量（至 21:30）\n\n"
        "盘后增量章节：20:40 某龙头发布重大重组预案。\n",
        encoding="utf-8",
    )
    # 将 mtime 设为 > 14 天之后（模拟归档重整后 mtime 超过 14 天窗口的真实历史文件）
    far_ts = _dt.datetime(2026, 11, 20, 12, 0, 0, tzinfo=_TZ_SH).timestamp()
    os.utime(rev_file, (far_ts, far_ts))

    # 1. 启动 20261012 战役并在 15:00 调 /replay/reveal -> 必须拦截！
    rs = client.post("/api/p/sim/replay/start", json={"start_date": "20261012", "campaign_days": 2, "watchlist": ["000858.SZ"]}).json()
    uid = rs["session"]["session_id"]
    rev_1500 = client.post("/api/p/sim/replay/reveal", json={"session_id": uid}).json()["reveal"]["right_pane"]["daily_review"]
    assert rev_1500["found"] is True and rev_1500["future_filtered"] is True and rev_1500["content"] == ""

    # 2. 16:30 时点虽已过 16:00:25 收盘定格，但仍早于「盘后增量（至 21:30）」 -> 仍必须拦截！
    r_1630 = md.get_daily_review("20261012", as_of_date="20261012", as_of_time="16:30:00")
    assert r_1630["future_filtered"] is True and r_1630["content"] == ""

    # 3. 推进仿真时钟至晚间 21:35 后再次 reveal -> 正常放行！进入次一交易日 20261013 08:30 -> 正常放行！
    st = store.get_universe(uid)
    assert st is not None
    st["sim_time"] = "21:35:00"
    store.save_universe(st)
    replay.invalidate_fast_state(uid)
    rev_2135 = client.post("/api/p/sim/replay/reveal", json={"session_id": uid}).json()["reveal"]["right_pane"]["daily_review"]
    assert rev_2135["future_filtered"] is False and "重大重组预案" in rev_2135["content"]

    r_next_day = md.get_daily_review("20261012", as_of_date="20261013", as_of_time="08:30:00")
    assert r_next_day["future_filtered"] is False and "重大重组预案" in r_next_day["content"]

    # 4. 仅含「收盘定格 16:00:25」无盘后增量的复盘，在 15:00 拦截、16:05 放行；且 dojo 共享同一过滤口径
    freeze_only = ctx._review_dir / "日复盘 2026-10-08.md"
    freeze_only.write_text("# 日复盘 2026-10-08\n> tick_feed 收盘定格 16:00:25\n收盘结构总结。\n", encoding="utf-8")
    os.utime(freeze_only, (far_ts, far_ts))
    assert md.get_daily_review("20261008", as_of_date="20261008", as_of_time="15:00:00")["future_filtered"] is True
    assert md.get_daily_review("20261008", as_of_date="20261008", as_of_time="16:05:00")["future_filtered"] is False

    dj = dojo.start_session(store, md, scenario="random_blind", ts_code="000858.SZ", start_date="20261008", target_days=2, blind=False)
    dj_rev = dojo.reveal_session(dj["uid"], store, md)["reveal"]["daily_review"]
    assert dj_rev["future_filtered"] is True and dj_rev["excerpt"] == ""


# ============================================================ C-4: 写实五档 fresh=False 与回放盘中 L2 板块全覆盖


def test_c4_order_quote_no_120_fake_book_and_fast_l2_sector_coverage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, store, md, _ = _build_oct_holiday_env(tmp_path, monkeypatch)
    hooks = ctx._hooks

    # 1. 盘前 08:30 / 休市日 20261006 / 当日无成交标的 300750.SZ -> fresh=False，空盘口，绝不伪造 120 手！
    for sc, exp_reason in (
        (SimContext(mode="replay", session_id="q_pre", as_of_date="20261008", as_of_time="08:30:00"), "pre_open_no_trade"),
        (SimContext(mode="replay", session_id="q_hol", as_of_date="20261006", as_of_time="10:30:00"), "non_trading_day"),
    ):
        oq_stale = hooks["sim.quotes"]("order_quote", sc, "000858.SZ")
        assert oq_stale["fresh"] is False
        assert oq_stale["stale_reason"] == exp_reason
        assert oq_stale["asks"] == [] and oq_stale["bids"] == []
        assert oq_stale["stats"]["total_vol"] == 0

    sc_halt = SimContext(mode="replay", session_id="q_halt", as_of_date="20261008", as_of_time="10:30:00")
    oq_halt = hooks["sim.quotes"]("order_quote", sc_halt, "300750.SZ")
    assert oq_halt["fresh"] is False and oq_halt["asks"] == [] and oq_halt["bids"] == []

    # 2. 有当日真实分钟成交 000858.SZ @ 10:30 -> fresh=True，合成五档 + total_vol / vol_ratio / turnover 齐全
    oq_ok = hooks["sim.quotes"]("order_quote", sc_halt, "000858.SZ")
    assert oq_ok["fresh"] is True
    assert len(oq_ok["asks"]) == 5 and len(oq_ok["bids"]) == 5
    assert all(lv["vol"] != 120 for lv in oq_ok["bids"])
    assert oq_ok["stats"]["total_vol"] == 12900
    assert oq_ok["stats"]["turnover"] is not None and oq_ok["stats"]["turnover"] > 0
    assert oq_ok["stats"]["vol_ratio"] is not None and oq_ok["stats"]["vol_ratio"] > 0

    # 3. 回放盘中 20 个主流 L2 板块（无 5m parquet，走 1m 批量路径 + ISO 日期键 / 残缺单板块混合回填）全覆盖且 < 1.5s
    conn_amv = sqlite3.connect(ctx._dbs["amv_board.db"])
    conn_tp = sqlite3.connect(ctx._dbs["track_pool.db"])
    l2_codes = [f"8811{i:02d}.TI" for i in range(1, 21)]
    for idx_s, scode in enumerate(l2_codes):
        conn_amv.execute("INSERT INTO sector_daily VALUES ('2026-10-08','L2',?,?,25.0,0.04,?,0.01,0.02,0.03)", (scode, f"板块{idx_s + 1}", idx_s + 2))
        for k in range(2):
            c6 = f"60{idx_s:02d}{k + 1:02d}"
            ts_c = f"{c6}.SH"
            conn_amv.execute("INSERT INTO stock_top VALUES ('2026-10-08',?,?,?,3e8,0.01,?)", (scode, c6, f"样本{c6}", k + 1))
            conn_tp.execute("INSERT INTO kline VALUES (?,'20261008',10.0,10.2,9.9,10.0,1e6,1e7)", (ts_c,))
            _write_1m_parquet(ctx._pdirs["tdx_1m"], ts_c, [(20261009, 935, 10.0, 10.3, 9.95, round(10.0 * (1.0 + (idx_s - 8) * 0.004), 2), 1800.0)])
    conn_amv.commit()
    conn_amv.close()
    conn_tp.commit()
    conn_tp.close()
    replay_amv.clear_cache()

    sc_sec = SimContext(mode="replay", session_id="sec_cov", as_of_date="20261009", as_of_time="10:00:00")
    t_s = time.perf_counter()
    stripped_raw = {"dates": {"2026-10-09": [{"ts": "2026-10-09 09:40:00", "all": 0.6, "boards": {}}]}}
    trk_doc = replay_amv.build_sector_track_doc(md, sc_sec, raw_panel_doc=stripped_raw)
    elapsed_s = time.perf_counter() - t_s
    assert elapsed_s < 1.5
    assert trk_doc is not None and "20261009" in trk_doc["dates"]
    boards_0940 = trk_doc["dates"]["20261009"][-1]["boards"]
    assert set(l2_codes).issubset(set(boards_0940))
    assert all(boards_0940[c].get("change_pct") is not None for c in l2_codes)

    pure_synth_doc = replay_amv.build_sector_track_doc(md, sc_sec, raw_panel_doc={"dates": {}})
    assert pure_synth_doc is not None and set(l2_codes).issubset(set(pure_synth_doc["dates"]["20261009"][-1]["boards"]))

    live_secs = replay_amv.build_amv_live_sectors(md, sc_sec)
    assert set(l2_codes).issubset(set(live_secs["sectors"]))


# ============================================================ C-5: 复盘表「卖后5日+」未满窗口过滤与微浮盈文案


def test_c5_post_exit_5d_window_filter_and_low_mfe_verdict_copy() -> None:
    st = {"uid": "u_c5", "name": "C5测试", "mode": "tm_campaign", "trade_date": "20261013", "initial_cash": 100000.0, "cash": 99200.0, "realized_pnl": -800.0, "positions": {}, "equity_curve": []}
    rts = [
        {
            "ts_code": "000858.SZ", "name": "五粮液", "entry_date": "20261008", "exit_date": "20261009",
            "pnl": 300.0, "pnl_pct": 0.6, "r_multiple": 0.3, "mae_pct": -0.5, "mfe_pct": 2.0, "capture_ratio": 0.30,
            "post_exit_mfe_pct": 8.0, "post_exit_window_days": 5, "post_exit_window_complete": True,
            "is_sold_too_early": True, "discipline_status": "plan", "discipline_flags": [], "env_regime": "多", "logic_tag": "低吸",
        },
        {
            "ts_code": "300750.SZ", "name": "宁德时代", "entry_date": "20261009", "exit_date": "20261012",
            "pnl": 100.0, "pnl_pct": 0.2, "r_multiple": 0.1, "mae_pct": -0.8, "mfe_pct": 1.2, "capture_ratio": 0.17,
            "post_exit_mfe_pct": 1.5, "post_exit_window_days": 1, "post_exit_window_complete": False,
            "is_sold_too_early": False, "discipline_status": "plan", "discipline_flags": [], "env_regime": "多", "logic_tag": "突破",
        },
    ]
    summary = analytics.compute_summary(st, [], [], rts)
    # 仅完整 5 日窗口的第一笔（8.0%）计入均值，未满 5 日的第二笔（1.5%）绝不拉低均值！
    assert summary["avg_post_exit_mfe_pct"] == pytest.approx(8.0)

    summary_none = analytics.compute_summary(st, [], [], [rts[1]])
    assert summary_none["avg_post_exit_mfe_pct"] is None

    md_text = analytics.generate_postmortem_markdown(st, summary, rts)
    assert "| 8.00% |" in md_text
    assert "| —(仅1日) |" in md_text
    assert "持有期最大浮盈有限，买点位置偏差较大" in md_text
    assert "做对方向却吐回大半利润" not in md_text
