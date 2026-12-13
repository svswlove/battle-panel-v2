# -*- coding: utf-8 -*-
"""app/plugins/sim/tests/test_dojo.py · 模式二 K 线训练道场全场景、双盲防泄露与揭晓时刻测试。"""
from __future__ import annotations

import datetime as _dt
import json
import sqlite3
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.plugins.sim import dojo
from app.plugins.sim.market_data import SimMarketData
from app.plugins.sim.store import SimStore


class _DojoCtx:
    def __init__(self, tmp_path: Path, dbs: dict[str, Path], pdirs: dict[str, Path], rdir: Path) -> None:
        self.data_dir = tmp_path / "sim_out"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._dbs = dbs
        self._pdirs = pdirs
        self._rdir = rdir
        self._names = {
            "names": {
                "000858": "五粮液",
                "300750": "宁德时代",
                "600519": "贵州茅台",
                "002428": "云南锗业",
                "688981": "中芯国际",
                "002230": "科大讯飞",
            },
            "etfs": {"510300": "沪深300ETF"},
        }

    def db_read(self, name: str) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._dbs[name]))
        conn.row_factory = sqlite3.Row
        return conn

    def parquet_dir(self, name: str) -> Path:
        return self._pdirs[name]

    def json_read(self, name: str) -> Any:
        if name == "stock_names":
            return self._names
        raise FileNotFoundError(name)

    def text_dir(self, name: str) -> Path:
        if name == "daily_review":
            return self._rdir
        raise FileNotFoundError(name)

    def panel_json(self, name: str) -> dict[str, Any]:
        if name == "panic_breadth":
            return {"series": [{"date": "20250210", "panic": 35.0, "state": "偏暖"}]}
        raise FileNotFoundError(name)

    def output_read(self, plugin_id: str, name: str, default: Any = None) -> Any:
        if (plugin_id, name) == ("thermometer", "index_880008_series"):
            return {"series": [{"date": f"202501{d:02d}", "close": 1000.0 + d * 2} for d in range(1, 25)]}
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


def _build_dojo_env(tmp_path: Path) -> tuple[SimStore, SimMarketData, list[str]]:
    # 构造 45 个连续交易日，6 只流动性股票（含明显龙头/跟风与先涨后跌走势）
    dates: list[str] = []
    cur = _dt.date(2025, 1, 2)
    while len(dates) < 45:
        if cur.weekday() < 5:
            dates.append(cur.strftime("%Y%m%d"))
        cur += _dt.timedelta(days=1)

    tp_db = tmp_path / "track_pool.db"
    conn = sqlite3.connect(tp_db)
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL)")
    conn.execute("CREATE TABLE factor (ts_code TEXT, trade_date TEXT, qfq_scale REAL, qfq_offset REAL)")
    conn.execute("CREATE TABLE corp_action (ts_code TEXT, event_date INTEGER, m REAL, c REAL)")
    conn.execute(
        "CREATE TABLE sentiment (trade_date TEXT, ts TEXT, stage TEXT, stage_note TEXT, zt_total REAL, "
        "dt_total REAL, height REAL, lb2plus REAL, up_cnt REAL, down_cnt REAL, reseal_rate REAL, premium REAL)"
    )

    stocks = [
        ("000858.SZ", "五粮液", 120.0, 0.012, -0.025),   # 先涨后跌（适合高位退潮）
        ("300750.SZ", "宁德时代", 200.0, 0.015, 0.032),  # 真龙主升
        ("600519.SH", "贵州茅台", 1500.0, 0.004, 0.003), # 慢牛
        ("002428.SZ", "云南锗业", 30.0, 0.018, -0.015),  # 高波动
        ("688981.SH", "中芯国际", 85.0, 0.014, 0.020),   # 中军
        ("002230.SZ", "科大讯飞", 50.0, 0.008, -0.005),  # 跟风
    ]
    d5m = tmp_path / "tdx_5m"
    d1m = tmp_path / "tdx_1m"
    d5m.mkdir()
    d1m.mkdir()

    for ts, _nm, base, drift1, drift2 in stocks:
        px = base
        rows_5m_td: list[int] = []
        rows_5m_hm: list[int] = []
        rows_5m_o: list[float] = []
        rows_5m_h: list[float] = []
        rows_5m_l: list[float] = []
        rows_5m_c: list[float] = []
        rows_5m_v: list[float] = []
        rows_5m_a: list[float] = []
        for idx, d8 in enumerate(dates):
            step_r = drift1 if idx < 22 else drift2
            o = round(px, 2)
            c = round(max(1.0, px * (1.0 + step_r)), 2)
            h = round(max(o, c) * 1.012, 2)
            l = round(min(o, c) * 0.988, 2)
            conn.execute("INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)", (ts, d8, o, h, l, c, 2_000_000.0, 2e8))
            conn.execute("INSERT INTO factor VALUES (?,?,?,?)", (ts, d8, 1.0, 0.0))
            for hm, frac in ((935, 0.25), (1000, 0.50), (1030, 0.70), (1400, 0.85), (1500, 1.0)):
                mid = round(o + (c - o) * frac, 2)
                rows_5m_td.append(int(d8))
                rows_5m_hm.append(hm)
                rows_5m_o.append(o if hm == 935 else round(o + (c - o) * (frac - 0.15), 2))
                rows_5m_h.append(max(mid, o) * 1.004)
                rows_5m_l.append(min(mid, o) * 0.996)
                rows_5m_c.append(mid)
                rows_5m_v.append(4000.0)
                rows_5m_a.append(mid * 400000.0)
            px = c
        tbl = pa.table({
            "trade_date": pa.array(rows_5m_td, type=pa.int32()),
            "hhmm": pa.array(rows_5m_hm, type=pa.int32()),
            "open": pa.array(rows_5m_o, type=pa.float32()),
            "high": pa.array(rows_5m_h, type=pa.float32()),
            "low": pa.array(rows_5m_l, type=pa.float32()),
            "close": pa.array(rows_5m_c, type=pa.float32()),
            "vol_lots": pa.array(rows_5m_v, type=pa.float32()),
            "amount": pa.array(rows_5m_a, type=pa.float32()),
        })
        pq.write_table(tbl, d5m / f"{ts.split('.')[0]}.parquet")

    for idx, d8 in enumerate(dates):
        stage = "冰点" if idx in (16, 17, 18) else ("高潮" if idx in (20, 21, 22) else ("退潮" if idx in (23, 24) else "发酵"))
        zt = 25 if stage == "冰点" else (95 if stage == "高潮" else 55)
        dt = 22 if stage in ("冰点", "退潮") else 3
        conn.execute(
            "INSERT INTO sentiment VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (d8, "close", stage, f"{stage}日", zt, dt, 5, 10, 2800, 2000, 68.0, 1.5),
        )
    conn.commit()
    conn.close()

    amv_db = tmp_path / "amv_board.db"
    conn2 = sqlite3.connect(amv_db)
    conn2.execute("CREATE TABLE daily_total (date TEXT, total REAL)")
    conn2.execute("CREATE TABLE sector_daily (date TEXT, level TEXT, code TEXT, name TEXT, amv REAL, share REAL, rank INTEGER, d1 REAL, d5 REAL, d20 REAL)")
    conn2.execute("CREATE TABLE stock_top (date TEXT, sector_code TEXT, stock_code TEXT, stock_name TEXT, amt REAL, contrib REAL, rank INTEGER)")
    for idx, d8 in enumerate(dates):
        iso = f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"
        tot = 100.0 + idx * 1.2 if idx < 24 else 128.0 - (idx - 24) * 1.8
        conn2.execute("INSERT INTO daily_total VALUES (?,?)", (iso, tot))
        conn2.execute(
            "INSERT INTO sector_daily VALUES (?,?,?,?,?,?,?,?,?,?)",
            (iso, "L2", "881121.TI", "核心半导体", 60.0, 0.09, 1, 0.038, 0.09, 0.16),
        )
        for rnk, (ts, nm, *_rest) in enumerate(stocks, start=1):
            conn2.execute(
                "INSERT INTO stock_top VALUES (?,?,?,?,?,?,?)",
                (iso, "881121.TI", ts.split(".")[0], nm, 5e9 - rnk * 3e8, 0.02, rnk),
            )
    conn2.commit()
    conn2.close()

    news_db = tmp_path / "news.db"
    conn3 = sqlite3.connect(news_db)
    conn3.execute("CREATE TABLE news_raw (uid TEXT, trade_date TEXT, source_ts INTEGER, title TEXT, stock_codes TEXT)")
    conn3.commit()
    conn3.close()

    rdir = tmp_path / "daily_review"
    rdir.mkdir()
    for d8 in dates[15:30]:
        iso = f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"
        (rdir / f"日复盘 {iso}.md").write_text(f"# 日复盘 {iso}\n今日主线核心半导体强势领涨，注意节奏。", encoding="utf-8")

    ctx = _DojoCtx(
        tmp_path,
        {"track_pool.db": tp_db, "amv_board.db": amv_db, "news.db": news_db},
        {"tdx_5m": d5m, "tdx_1m": d1m},
        rdir,
    )
    return SimStore(ctx=ctx), SimMarketData(ctx=ctx), dates


def test_all_seven_scenarios_and_strict_blind_no_leak(tmp_path: Path) -> None:
    store, md, dates = _build_dojo_env(tmp_path)
    assert len(dojo.list_scenarios()) == 7

    # 预置一条错题本记录用于 mistake_retest
    mst = store.add_mistake({
        "ts_code": "000858.SZ",
        "name": "五粮液",
        "entry_date": dates[21],
        "exit_date": dates[26],
        "pnl_pct": -7.5,
        "mistake_tags": ["高位追涨"],
    })

    for sc in ("ice_rebound", "mainline_divergence", "trend_hold", "high_fade", "mistake_retest", "random_blind"):
        sess = dojo.start_session(store, md, scenario=sc, blind=True, seed=42, mistake_id=mst["id"])
        uid = sess["uid"]
        st_raw = store.get_universe(uid)
        assert st_raw is not None
        meta_d = st_raw["meta"]["dojo"]
        real_code6 = meta_d["ts_code"].split(".")[0]
        real_name = meta_d["real_name"]
        real_date = meta_d["start_date"]
        real_iso = f"{real_date[:4]}-{real_date[4:6]}-{real_date[6:8]}"

        # 严格防泄露：揭晓前序列化整个返回体，绝不允许出现真实代码/名称/日期/真实板块名！
        blob = json.dumps(sess, ensure_ascii=False)
        assert real_code6 not in blob, f"场景 {sc} 泄露了真实代码 {real_code6}"
        assert real_name not in blob, f"场景 {sc} 泄露了真实名称 {real_name}"
        assert real_date not in blob and real_iso not in blob, f"场景 {sc} 泄露了真实日期 {real_date}"
        assert "核心半导体" not in blob, f"场景 {sc} 泄露了真实板块名"
        assert sess["display_code"].startswith("代号-")
        assert sess["bars"][-1]["close"] == pytest.approx(100.0, abs=0.05)


def test_dojo_intraday_step_order_mapping_and_reveal(tmp_path: Path) -> None:
    store, md, dates = _build_dojo_env(tmp_path)
    mst = store.add_mistake({
        "ts_code": "300750.SZ",
        "name": "宁德时代",
        "entry_date": dates[22],
        "exit_date": dates[28],
        "pnl_pct": -3.2,
    })
    sess = dojo.start_session(store, md, scenario="mistake_retest", blind=True, seed=7, mistake_id=mst["id"])
    uid = sess["uid"]

    # 盘中 30m 步进 → 自动滚到次日并合成未收盘日 K + 输出分时
    st1 = dojo.step_session(uid, store, md, step="30m")
    assert st1["session"]["sim_time"] == "10:00:00"
    assert len(st1["session"]["intraday_bars"]) >= 2

    # 双盲归一化价下单（100 坐标系设止损 95），验证内部精确映射回真实原始价（~200+）
    ord_res = dojo.place_dojo_order(
        uid,
        store,
        md,
        {
            "side": "BUY",
            "position_pct": 0.3,
            "order_type": "market",
            "stop_loss_1r": 95.0,
            "logic_tag": "回踩均线",
            "mood_tag": "冷静",
            "force_override": True,
        },
    )
    assert ord_res["ok"] is True
    assert ord_res["execution"]["price"] > 150.0  # 真实原始价（宁德时代 ~200+），非 100 归一化价！
    assert ord_res["session"]["position"]["avg_cost"] == pytest.approx(100.0, abs=15.0)

    # 再推进 3 日并卖出 + 揭晓
    dojo.step_session(uid, store, md, step="3d")
    sell_res = dojo.place_dojo_order(uid, store, md, {"side": "SELL", "position_pct": 1.0, "order_type": "market"})
    assert sell_res["ok"] is True

    rev = dojo.reveal_session(uid, store, md)
    rep = rev["reveal"]
    assert rep["ts_code"] == "300750.SZ"
    assert rep["name"] == "宁德时代"
    assert rep["grade"] in ("S", "A", "B", "C", "D")
    assert rep["benchmarks"]["mistake_orig_pnl_pct"] == -3.2
    assert rep["benchmarks"]["buy_and_hold_pct"] is not None
    assert rep["daily_review"]["found"] is True
    assert "post_reveal_bars" in rev["session"]
    # 错题本重考次数已递增
    updated_m = store.list_mistakes(ts_code="300750.SZ")[0]
    assert updated_m["retest_count"] == 1


def test_dojo_high_fade_pass_rewards_high_grade_and_mainline_seat(tmp_path: Path) -> None:
    store, md, dates = _build_dojo_env(tmp_path)

    # 1. 高位退潮逃生：全程 PASS 空仓，若标的下跌则给空仓避险大师高分
    # 使用 000858.SZ（idx>=22 每日 -2.5%）通过 mistake_retest / high_fade 精准验证
    sess = dojo.start_session(store, md, scenario="high_fade", blind=True, seed=1)
    uid = sess["uid"]
    st_raw = store.get_universe(uid)
    assert st_raw is not None
    # 强行锁定到下跌段标的 000858.SZ 验证空仓评分逻辑
    st_raw["meta"]["dojo"]["ts_code"] = "000858.SZ"
    st_raw["meta"]["dojo"]["start_date"] = dates[22]
    st_raw["meta"]["dojo"]["run_dates"] = dates[22:30]
    st_raw["trade_date"] = dates[22]
    store.save_universe(st_raw)

    dojo.step_session(uid, store, md, step="5d", pass_action=True)
    rev = dojo.reveal_session(uid, store, md)
    assert rev["reveal"]["grade"] in ("S", "A")
    assert rev["reveal"]["quadrant"] == "空仓避险大师"

    # 2. 主线多票卡位训练：同屏 4~6 只匿名候选股 -> 选龙分配 -> 快进 5 日 -> 揭晓真龙
    ms = dojo.start_session(store, md, scenario="mainline_seat", blind=True, seed=3)
    ms_uid = ms["uid"]
    assert ms["multi_stock"] is True
    assert 4 <= len(ms["candidates"]) <= 6
    ms_blob = json.dumps(ms, ensure_ascii=False)
    assert "300750" not in ms_blob and "核心半导体" not in ms_blob

    # 给第一只与第二只候选股分配仓位并快进揭晓
    c1, c2 = ms["candidates"][0]["candidate_id"], ms["candidates"][1]["candidate_id"]
    dojo.place_dojo_order(ms_uid, store, md, {"candidate_id": c1, "position_pct": 0.6})
    dojo.place_dojo_order(ms_uid, store, md, {"candidate_id": c2, "position_pct": 0.4})
    ms_rev = dojo.reveal_session(ms_uid, store, md)
    assert ms_rev["reveal"]["multi_stock"] is True
    assert ms_rev["reveal"]["grade"] in ("S", "A", "B", "C", "D")
    assert len(ms_rev["reveal"]["ranking"]) >= 4
    assert ms_rev["reveal"]["sector_name"] == "核心半导体"
    assert ms_rev["session"]["revealed"] is True


def test_v2_dojo_free_intraday_t_cost_kline_adapters_checkpoint_and_cond_order(tmp_path: Path) -> None:
    """验证 V2 道场：自由训练、分时做 T 底仓成本线、kline/intraday v2 同构适配、存档点回档与条件单触发。"""
    store, md, dates = _build_dojo_env(tmp_path)

    # 1. 自由指定任意标的 + 起始日（mode="free" 自动不脱敏）+ 50% 底仓做 T + 分时视图
    sess = dojo.start_session(
        store,
        md,
        mode="intraday",
        blind=False,
        ts_code="300750.SZ",
        start_date=dates[22],
        base_pos_pct=50,
        initial_cash=200000.0,
    )
    uid = sess["uid"]
    assert sess["blind"] is False
    assert sess["train_mode"] == "intraday"
    assert sess["sim_time"] == "09:31:00"
    assert sess["display_code"] == "300750.SZ"
    # 开局未点 +1m 时分时图立即可见（至少含 09:30 开盘锚点且 avg > 0）
    st_init = store.get_universe(uid)
    assert st_init is not None
    intra_init = dojo.build_dojo_intraday(st_init, store, md)
    assert intra_init["stale"] is False and len(intra_init["points"]) >= 1
    assert intra_init["points"][0]["t"] == "09:30" and intra_init["points"][0]["avg"] > 0
    # 底仓 T+0 当日可卖且 avg_cost 有效
    assert sess["position"] is not None and sess["position"]["available_qty"] == sess["position"]["qty"]
    assert sess["position"]["avg_cost"] > 0
    assert sess["t_cost"] is not None and sess["t_cost"]["enabled"] is True

    # 2. 步进到 10:01 后先高抛一半做 T，验证 kline / intraday v2 同构接口及步进后底仓 avg_cost 不归零
    st_step = dojo.step_session(uid, store, md, step="30m")
    assert st_step["session"]["position"]["avg_cost"] > 0
    st_now = store.get_universe(uid)
    assert st_now is not None

    kl_d = dojo.build_dojo_kline(st_now, store, md, period="d", limit=60)
    assert kl_d["version"] == "kline-2" and kl_d["code"] == "300750.SZ"
    assert len(kl_d["bars"]) >= 10
    assert {"t", "o", "h", "l", "c", "v", "yellow", "white", "chg", "amp"} <= set(kl_d["bars"][-1])

    kl_w = dojo.build_dojo_kline(st_now, store, md, period="w", limit=30)
    assert kl_w["period"] == "w" and len(kl_w["bars"]) >= 2

    kl_m5 = dojo.build_dojo_kline(st_now, store, md, period="m5", limit=60)
    assert kl_m5["period"] == "m5" and len(kl_m5["bars"]) >= 1

    intra = dojo.build_dojo_intraday(st_now, store, md)
    assert intra["ok"] is True and intra["session"]["slot_count"] == 241
    assert len(intra["points"]) >= 2
    assert {"t", "close", "avg", "volume", "amount", "cum_volume"} <= set(intra["points"][-1])
    assert intra["pre_close"] is not None and intra["last"] is not None
    assert intra["t_cost"] is not None

    # 3. 存档点保存 (P) -> 卖出做 T -> 恢复存档点验证零污染还原
    cp_res = dojo.save_checkpoint(uid, store, md, label="早盘起点")
    cp_id = cp_res["checkpoint"]["id"]
    cash_at_cp = cp_res["session"]["account"]["cash"]
    qty_at_cp = cp_res["session"]["position"]["qty"]

    sell_res = dojo.place_dojo_order(uid, store, md, {"side": "SELL", "position_pct": 0.5, "order_type": "market"})
    assert sell_res["ok"] is True
    assert sell_res["session"]["position"]["qty"] < qty_at_cp
    assert len(sell_res["session"]["executions"]) == 1

    restored = dojo.restore_checkpoint(uid, store, md, checkpoint_id=cp_id)
    assert restored["session"]["account"]["cash"] == pytest.approx(cash_at_cp, abs=0.01)
    assert restored["session"]["position"]["qty"] == qty_at_cp
    assert restored["session"]["position"]["avg_cost"] > 0
    assert len(restored["session"]["executions"]) == 0  # 回档后视图干净
    st_restored = store.get_universe(uid)
    assert st_restored is not None
    intra_restored = dojo.build_dojo_intraday(st_restored, store, md)
    assert intra_restored["stale"] is False and len(intra_restored["points"]) >= 2
    assert all(pt["avg"] is not None and pt["avg"] > 0 for pt in intra_restored["points"])

    # 4. 道场条件单（挂高位止盈卖单，推进次日自动触发成交）
    cond_res = dojo.add_dojo_cond_order(
        uid,
        store,
        md,
        {"type": "take_profit", "side": "SELL", "qty": 100, "trigger_price": 1.0, "note": "测试必触发"},
    )
    assert cond_res["ok"] is True
    step_trig = dojo.step_session(uid, store, md, step="1d")
    assert any(ev.get("type") == "cond_executed" for ev in step_trig["events"])

    # 5. 双盲态 /kline 与 /intraday 严格脱敏防泄露
    blind_s = dojo.start_session(store, md, mode="blind", filter_flat=True, seed=9)
    b_st = store.get_universe(blind_s["uid"])
    assert b_st is not None
    b_kl = dojo.build_dojo_kline(b_st, store, md, period="d", limit=40)
    b_intra = dojo.build_dojo_intraday(b_st, store, md)
    real_c6 = b_st["meta"]["dojo"]["ts_code"].split(".")[0]
    real_d8 = b_st["meta"]["dojo"]["start_date"]
    assert real_c6 not in json.dumps(b_kl, ensure_ascii=False)
    assert real_d8 not in json.dumps(b_kl, ensure_ascii=False)
    assert real_c6 not in json.dumps(b_intra, ensure_ascii=False)
    assert b_kl["bars"][-1]["c"] == pytest.approx(100.0, abs=0.05)


def test_v2_dojo_intraday_zero_amount_avg_and_restore_self_heal(tmp_path: Path) -> None:
    """验证分时道场：无 amount 分钟点按 sum(price*vol)/sum(vol) 兜底算 avg，且回档旧存档点自动修复 avg 与 avg_cost。"""
    store, md, dates = _build_dojo_env(tmp_path)
    target_d8 = dates[22]
    ts_code = "300750.SZ"

    # 写入无 amount（全 0）的 1m parquet，验证兜底 VWAP 均价
    d1m = md._get_parquet_dir("tdx_1m")  # noqa: SLF001
    assert d1m is not None
    tbl_1m = pa.table({
        "trade_date": pa.array([int(target_d8)] * 4, type=pa.int32()),
        "hhmm": pa.array([931, 932, 933, 934], type=pa.int32()),
        "open": pa.array([250.0, 252.0, 254.0, 256.0], type=pa.float32()),
        "high": pa.array([252.5, 254.5, 256.5, 258.0], type=pa.float32()),
        "low": pa.array([249.5, 251.5, 253.5, 255.0], type=pa.float32()),
        "close": pa.array([252.0, 254.0, 256.0, 258.0], type=pa.float32()),
        "vol_lots": pa.array([1000.0, 2000.0, 3000.0, 0.0], type=pa.float32()),
        "amount": pa.array([0.0, 0.0, 0.0, 0.0], type=pa.float32()),
    })
    pq.write_table(tbl_1m, d1m / f"{ts_code}.parquet")

    # 1. 启动 train_view="intraday" → 默认 09:31:00，立即有 [09:30, 09:31] 且 avg > 0
    sess = dojo.start_session(
        store,
        md,
        mode="free",
        train_view="intraday",
        ts_code=ts_code,
        start_date=target_d8,
        base_pos_pct=50,
    )
    uid = sess["uid"]
    assert sess["sim_time"] == "09:31:00"
    st0 = store.get_universe(uid)
    assert st0 is not None
    i0 = dojo.build_dojo_intraday(st0, store, md)
    assert i0["stale"] is False
    assert [p["t"] for p in i0["points"]] == ["09:30", "09:31"]
    assert i0["points"][0]["avg"] == pytest.approx(250.0, abs=0.05)
    assert i0["points"][1]["avg"] == pytest.approx(252.0, abs=0.05)

    # 2. 步进到 09:34 → 验证无 amount 兜底加权均价 & 0 成交量分钟沿用上根有效 avg
    dojo.step_session(uid, store, md, minutes=3)
    st1 = store.get_universe(uid)
    assert st1 is not None
    i1 = dojo.build_dojo_intraday(st1, store, md)
    assert [p["t"] for p in i1["points"]] == ["09:30", "09:31", "09:32", "09:33", "09:34"]
    exp_933 = (252.0 * 1000 + 254.0 * 2000 + 256.0 * 3000) / 6000.0
    assert i1["points"][3]["avg"] == pytest.approx(exp_933, abs=0.01)
    assert i1["points"][4]["avg"] == pytest.approx(exp_933, abs=0.01)

    # 3. 保存存档点并模拟旧版 checkpoint（含 sim_time=09:30:00、lots 旧键 'cost'、avg_cost=0.0）→ 回档自动修复
    cp = dojo.save_checkpoint(uid, store, md, label="测试存档")
    cp_id = cp["checkpoint"]["id"]
    st_edit = store.get_universe(uid)
    assert st_edit is not None
    snap = st_edit["meta"]["dojo"]["checkpoints"][-1]["snapshot"]
    snap["sim_time"] = "09:30:00"
    pos_s = snap["positions"][ts_code]
    pos_s["avg_cost"] = 0.0
    pos_s["lots"] = [{"buy_date": dates[21], "qty": pos_s["qty"], "cost": 248.5}]
    store.save_universe(st_edit)

    rest = dojo.restore_checkpoint(uid, store, md, checkpoint_id=cp_id)
    assert rest["session"]["position"]["avg_cost"] == pytest.approx(248.5, abs=0.01)
    st_after = store.get_universe(uid)
    assert st_after is not None
    i_after = dojo.build_dojo_intraday(st_after, store, md)
    assert i_after["stale"] is False
    assert len(i_after["points"]) == 1 and i_after["points"][0]["t"] == "09:30"
    assert i_after["points"][0]["avg"] == pytest.approx(250.0, abs=0.05)


