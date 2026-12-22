# -*- coding: utf-8 -*-
"""app/plugins/sim/tests/test_destructive_v3.py · V3 破坏性压力测试与全链路边界验证。

覆盖 6 大破坏性压测维度（全部隔离于 tmp_path，绝不触碰生产 data/）：
1. 分时 T+0 连环买卖压测：买→立刻卖→再买→半仓卖→全平→资金不足边界→存档→推进→回档→再买，
   全程零 T+1 锁，现金 / 均价 / 已实现盈亏逐笔精确对账；
2. 集合竞价防未来 + 双盲脱敏真机实测：真机 eltdx 300059.SZ & 510300.SH 近期交易日，
   校验 09:10 为空、09:20 严格 <=09:20:00（绝无 09:21+ 与 14:57+）、09:31 完整 09:15–09:25，
   双盲态价格已缩放且日期零真实 YYYYMMDD 泄露；
3. 限价单不倒流撮合 + 挂单入队补撮合：09:35 探底 10.00、14:00 涨回 10.50 挂 10.10 限价买单，
   当刻必须 PENDING（绝不倒流成交），14:05 保持 PENDING，推演到 14:15 跌破 10.10 才准确成交；
4. 无止损买入秒成交：道场与普通宇宙下单不传 stop_loss_1r 均不再返回 needs_confirm=True；
5. 恐慌度全时段边界压测：09:10 (closed, intraday_series=[])、10:30 (live, 逐分钟到 10:30, limit_down=None)、
   14:59 (无 flat 冻结畸变)、15:00 (close 精确 3 维)；
6. 时间边界与并发破坏：同日倒退 target_time、午休 12:15 钳位、废弃 mode="split" 规范化、
   多线程并发 /step + /order 零崩溃且账本与成交流水 100% 一致。
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import re
import shutil
import threading
import types
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import contract, paths, quotes as core_quotes, sim_clock
from app.core import main as core_main
from app.core.contract import SimContext
from app.plugins.sim import backend as sim_backend
from app.plugins.sim import dojo, replay
from app.plugins.sim.market_data import SimMarketData
from app.plugins.sim.store import SimStore
from app.plugins.sim.tests.test_dojo import _build_dojo_env
from app.plugins.sim.tests.test_replay import _build_replay_fixture


def _assert_accounting_consistent(
    state: dict[str, Any],
    execs: list[dict[str, Any]],
    ts_code: str,
    *,
    tol: float = 0.15,
) -> None:
    """从 initial_cash + 全量 executions 独立重算现金、持仓股数、成本与已实现盈亏，并与 state 逐项对账。"""
    init_cash = float(state["initial_cash"])
    cash_calc = init_cash
    realized_calc = 0.0
    lots: list[list[float]] = []  # [qty, unit_cost]

    for ex in execs:
        if ex.get("ts_code") != ts_code:
            continue
        side = str(ex["side"]).upper()
        qty = int(ex["qty"])
        amt = float(ex["amount"])
        fee = float(ex.get("fee") or 0.0)
        if side == "BUY":
            cash_calc = round(cash_calc - amt - fee, 2)
            unit_cost = round((amt + fee) / qty, 4)
            lots.append([qty, unit_cost])
        elif side == "SELL":
            cash_calc = round(cash_calc + amt - fee, 2)
            rem = qty
            cost_closed = 0.0
            new_lots: list[list[float]] = []
            for lq, lc in lots:
                if rem > 0:
                    take = min(int(lq), rem)
                    cost_closed += take * lc
                    rem -= take
                    left = int(lq) - take
                    if left > 0:
                        new_lots.append([left, lc])
                else:
                    new_lots.append([lq, lc])
            assert rem == 0, f"卖出股数超过持仓: 多卖 {rem} 股"
            lots = new_lots
            realized_calc = round(realized_calc + round((amt - fee) - cost_closed, 2), 2)

    qty_calc = int(sum(int(lq) for lq, _ in lots))
    pos = (state.get("positions") or {}).get(ts_code)
    state_qty = int(pos.get("qty") or 0) if isinstance(pos, dict) else 0

    assert state_qty == qty_calc, f"持仓股数漂移: state={state_qty} vs execs_calc={qty_calc}"
    assert float(state["cash"]) == pytest.approx(cash_calc, abs=tol), (
        f"现金账本不一致: state={state['cash']} vs execs_calc={cash_calc}"
    )
    assert float(state.get("realized_pnl") or 0.0) == pytest.approx(realized_calc, abs=tol), (
        f"已实现盈亏不一致: state={state.get('realized_pnl')} vs execs_calc={realized_calc}"
    )
    if qty_calc > 0:
        assert isinstance(pos, dict)
        avg_calc = sum(lq * lc for lq, lc in lots) / qty_calc
        assert float(pos.get("avg_cost") or 0.0) == pytest.approx(avg_calc, abs=0.02), (
            f"持仓均价不一致: state={pos.get('avg_cost')} vs calc={avg_calc}"
        )
    else:
        assert float(state["cash"]) - init_cash == pytest.approx(realized_calc, abs=tol)


def _isolate_full_app_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    real_out = paths.OUT_DIR
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    paper_dir = tmp_path / "paper"
    paper_dir.mkdir(parents=True, exist_ok=True)
    real_idx = real_out / "thermometer" / "index_880008_series.json"
    if real_idx.is_file():
        dst = out_dir / "thermometer"
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(real_idx, dst / "index_880008_series.json")
    monkeypatch.setenv("PANEL_V2_OUT_DIR", str(out_dir))
    monkeypatch.setenv("PANEL_V2_PAPER_DIR", str(paper_dir))
    monkeypatch.setattr(paths, "OUT_DIR", out_dir)
    monkeypatch.setattr(paths, "PANEL_HISTORY_DIR", out_dir / "panel_history")
    monkeypatch.setattr(paths, "PAPER_STATE_DIR", paper_dir)
    return out_dir


def _write_1m_parquet(d1m: Path, ts_code: str, d8: str, rows: list[tuple[int, float, float, float, float, float]]) -> None:
    """写入测试用 1m parquet：rows=(hhmm, open, high, low, close, vol_lots)。"""
    tbl = pa.table({
        "trade_date": pa.array([int(d8)] * len(rows), type=pa.int32()),
        "hhmm": pa.array([r[0] for r in rows], type=pa.int32()),
        "open": pa.array([r[1] for r in rows], type=pa.float32()),
        "high": pa.array([r[2] for r in rows], type=pa.float32()),
        "low": pa.array([r[3] for r in rows], type=pa.float32()),
        "close": pa.array([r[4] for r in rows], type=pa.float32()),
        "vol_lots": pa.array([r[5] for r in rows], type=pa.float32()),
        "amount": pa.array([r[4] * r[5] * 100.0 for r in rows], type=pa.float32()),
    })
    pq.write_table(tbl, d1m / f"{ts_code}.parquet")


# ============================================================ 1. 分时 T+0 连环买卖压测


def test_v3_t0_rapid_fire_buy_sell_checkpoint_accounting(tmp_path: Path) -> None:
    """买→立刻卖→再买→半仓卖→全平→资金不足→存档→推进→回档→再买，全程零 T+1 锁且账本精确自洽。"""
    store, md, dates = _build_dojo_env(tmp_path)
    target_d8 = dates[22]
    ts_code = "300750.SZ"
    d1m = md._get_parquet_dir("tdx_1m")  # noqa: SLF001
    assert d1m is not None
    _write_1m_parquet(
        d1m,
        ts_code,
        target_d8,
        [
            (931, 274.0, 276.0, 273.0, 275.0, 8000.0),
            (935, 275.0, 281.0, 274.5, 280.0, 9000.0),
            (940, 280.0, 280.5, 270.0, 272.0, 9000.0),
            (945, 272.0, 285.0, 271.5, 284.0, 9500.0),
            (950, 284.0, 290.0, 283.0, 288.0, 9500.0),
            (1000, 288.0, 289.0, 276.0, 278.0, 9000.0),
        ],
    )

    sess = dojo.start_session(
        store,
        md,
        mode="intraday",
        blind=False,
        ts_code=ts_code,
        start_date=target_d8,
        initial_cash=300000.0,
    )
    uid = sess["uid"]
    assert sess["t_plus_zero"] is True
    assert sess["sim_time"] == "09:31:00"

    def _check_t0_and_ledger(view_sess: dict[str, Any], *, expected_qty: int | None = None) -> None:
        pos_v = view_sess.get("position")
        if expected_qty == 0:
            assert pos_v is None
        elif pos_v is not None:
            if expected_qty is not None:
                assert pos_v["qty"] == expected_qty
            assert pos_v["available_qty"] == pos_v["qty"], f"T+0 不允许存在锁定股: {pos_v}"
            assert pos_v["t1_locked_qty"] == 0, f"T+0 t1_locked_qty 必须为 0: {pos_v}"
        st_disk = store.get_universe(uid)
        assert st_disk is not None
        active_execs, _ = dojo._active_dojo_execs_decs(st_disk, store)  # noqa: SLF001
        _assert_accounting_consistent(st_disk, active_execs, ts_code)

    # 1) 09:31 买入 200 股 -> 零 T+1 锁
    r1 = dojo.place_dojo_order(uid, store, md, {"side": "BUY", "qty": 200, "order_type": "market"})
    assert r1["ok"] is True and r1["status"] == "FILLED" and r1["needs_confirm"] is False
    _check_t0_and_ledger(r1["session"], expected_qty=200)

    # 2) 同分钟 09:31 立刻全卖 200 股 -> 秒成交全平
    r2 = dojo.place_dojo_order(uid, store, md, {"side": "SELL", "qty": 200, "order_type": "market"})
    assert r2["ok"] is True and r2["status"] == "FILLED"
    _check_t0_and_ledger(r2["session"], expected_qty=0)

    # 3) 推进到 09:35 再买 400 股
    dojo.step_session(uid, store, md, target_time="09:35:00")
    r3 = dojo.place_dojo_order(uid, store, md, {"side": "BUY", "qty": 400, "order_type": "market"})
    assert r3["ok"] is True and r3["status"] == "FILLED"
    _check_t0_and_ledger(r3["session"], expected_qty=400)

    # 4) 推进到 09:40 半仓卖（position_pct=0.5 -> 卖 200 留 200）
    dojo.step_session(uid, store, md, target_time="09:40:00")
    r4 = dojo.place_dojo_order(uid, store, md, {"side": "SELL", "position_pct": 0.5, "order_type": "market"})
    assert r4["ok"] is True and r4["status"] == "FILLED" and r4["execution"]["qty"] == 200
    _check_t0_and_ledger(r4["session"], expected_qty=200)

    # 5) 推进到 09:45 全平
    dojo.step_session(uid, store, md, target_time="09:45:00")
    r5 = dojo.place_dojo_order(uid, store, md, {"side": "SELL", "position_pct": 1.0, "order_type": "market"})
    assert r5["ok"] is True and r5["status"] == "FILLED" and r5["execution"]["qty"] == 200
    _check_t0_and_ledger(r5["session"], expected_qty=0)

    # 6) 资金不足边界（试图买 5000 股 ≈ 142 万 > ~30 万现金）-> REJECTED 且零污染
    cash_before_oob = store.get_universe(uid)["cash"]
    r_oob = dojo.place_dojo_order(uid, store, md, {"side": "BUY", "qty": 5000, "order_type": "market"})
    assert r_oob["ok"] is False and r_oob["status"] == "REJECTED"
    assert store.get_universe(uid)["cash"] == cash_before_oob
    _check_t0_and_ledger(r_oob["session"], expected_qty=0)

    # 7) 09:45 买入 200 股后存档
    r6 = dojo.place_dojo_order(uid, store, md, {"side": "BUY", "qty": 200, "order_type": "market"})
    assert r6["ok"] is True and r6["status"] == "FILLED"
    _check_t0_and_ledger(r6["session"], expected_qty=200)

    cp = dojo.save_checkpoint(uid, store, md, label="T0连环存档")
    cp_id = cp["checkpoint"]["id"]
    st_cp = store.get_universe(uid)
    assert st_cp is not None
    snap_cash = st_cp["cash"]
    snap_avg = st_cp["positions"][ts_code]["avg_cost"]
    snap_realized = st_cp["realized_pnl"]
    snap_exec_n = len(cp["session"]["executions"])

    # 8) 推进至 09:50 全卖，再推进至 10:00 再买 100
    dojo.step_session(uid, store, md, target_time="09:50:00")
    r7 = dojo.place_dojo_order(uid, store, md, {"side": "SELL", "position_pct": 1.0, "order_type": "market"})
    assert r7["ok"] is True and r7["status"] == "FILLED"
    dojo.step_session(uid, store, md, target_time="10:00:00")
    r8 = dojo.place_dojo_order(uid, store, md, {"side": "BUY", "qty": 100, "order_type": "market"})
    assert r8["ok"] is True and r8["status"] == "FILLED"
    _check_t0_and_ledger(r8["session"], expected_qty=100)

    # 9) 回档 -> 时钟、现金、持仓、均价、已实现盈亏、成交数全还原
    restored = dojo.restore_checkpoint(uid, store, md, checkpoint_id=cp_id)
    assert restored["session"]["sim_time"] == "09:45:00"
    assert restored["session"]["account"]["cash"] == pytest.approx(snap_cash, abs=0.01)
    assert restored["session"]["position"]["qty"] == 200
    assert restored["session"]["position"]["available_qty"] == 200
    assert restored["session"]["position"]["t1_locked_qty"] == 0
    assert restored["session"]["position"]["avg_cost"] == pytest.approx(snap_avg, abs=0.01)
    assert len(restored["session"]["executions"]) == snap_exec_n
    st_after_r = store.get_universe(uid)
    assert st_after_r is not None and st_after_r["realized_pnl"] == pytest.approx(snap_realized, abs=0.01)
    _check_t0_and_ledger(restored["session"], expected_qty=200)

    # 10) 回档后立即再买 100 股 -> 合计 300 股，零 T+1 锁，账本继续精确自洽
    r9 = dojo.place_dojo_order(uid, store, md, {"side": "BUY", "qty": 100, "order_type": "market"})
    assert r9["ok"] is True and r9["status"] == "FILLED"
    _check_t0_and_ledger(r9["session"], expected_qty=300)


# ============================================================ 2. 集合竞价防未来 + 双盲脱敏实测


def test_v3_real_auction_anti_lookahead_and_blind_desensitization(tmp_path: Path) -> None:
    """真机 eltdx 300059.SZ / 510300.SH 实测集合竞价防未来截断 + 双盲脱敏。"""
    today_d = dt.date.today()
    days = core_quotes.hist_call("workdays.trading_days", today_d - dt.timedelta(days=30), today_d)
    if not days:
        pytest.skip("当前环境无法连接 eltdx workdays.trading_days")
    recent_d8s = [d.strftime("%Y%m%d") for d in reversed(days[-10:])]

    class _RealQuotesCtx:
        def __init__(self, out_dir: Path) -> None:
            self.data_dir = out_dir
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.quotes = core_quotes

        def json_read(self, name: str) -> Any:
            if name == "stock_names":
                return {"names": {"300059": "东方财富"}, "etfs": {"510300": "沪深300ETF"}}
            raise FileNotFoundError(name)

    ctx = _RealQuotesCtx(tmp_path / "real_auc_out")
    store = SimStore(ctx=ctx)
    md = SimMarketData(ctx=ctx)

    # 为两只真机标的分别定位最近存在真实竞价数据的交易日
    tested: dict[str, str] = {}
    for code in ("300059.SZ", "510300.SH"):
        chosen_d8 = ""
        for cand in recent_d8s:
            probe = md.get_auction_series(code, cand, "09:31:00", session_id=f"probe_{code}")
            if len(probe) >= 5:
                chosen_d8 = cand
                break
        assert chosen_d8, f"近期交易日 {recent_d8s[:5]} 均未取到 {code} 真实集合竞价"
        tested[code] = chosen_d8

        # 09:10:00 必须为空（绝不提前泄露竞价）
        a_0910 = md.get_auction_series(code, chosen_d8, "09:10:00", session_id=f"s_{code}")
        assert a_0910 == [], f"{code} 09:10:00 应为空，实际 {len(a_0910)} 条"

        # 09:20:00 严格截断 <= 09:20:00（绝不含 09:21+ 或 14:57+）
        a_0920 = md.get_auction_series(code, chosen_d8, "09:20:00", session_id=f"s_{code}")
        assert len(a_0920) > 0, f"{code} {chosen_d8} 09:20:00 竞价不应为空"
        for pt in a_0920:
            hms = str(pt["t"]).split(" ")[-1]
            assert "09:15:00" <= hms <= "09:20:00", f"{code} 09:20:00 泄露未来竞价点: {pt}"
            assert pt["price"] > 0

        # 09:31:00 返回完整 09:15–09:25，且绝对剔除 14:57+ 尾盘竞价
        a_0931 = md.get_auction_series(code, chosen_d8, "09:31:00", session_id=f"s_{code}")
        assert len(a_0931) > len(a_0920), f"{code} 09:31:00 应包含 09:20–09:25 增量点"
        for pt in a_0931:
            hms = str(pt["t"]).split(" ")[-1]
            assert "09:15:00" <= hms <= "09:25:59", f"{code} 09:31:00 含越界竞价时间: {pt}"

    # 真机双盲分时道场：以 300059.SZ 在真实日 09:20:00 启动双盲训练，校验价格缩放与日期脱敏
    d8_300059 = tested["300059.SZ"]
    raw_auc_0920 = md.get_auction_series("300059.SZ", d8_300059, "09:20:00", session_id="s_300059.SZ")
    raw_px0 = float(raw_auc_0920[0]["price"])

    sess = dojo.start_session(
        store,
        md,
        mode="intraday",
        blind=True,
        ts_code="300059.SZ",
        start_date=d8_300059,
        start_time="09:20:00",
        initial_cash=200000.0,
    )
    uid = sess["uid"]
    st = store.get_universe(uid)
    assert st is not None
    scale = float(st["meta"]["dojo"]["scale_factor"])
    assert abs(scale - 1.0) > 0.2, f"300059.SZ 双盲缩放系数应偏离 1.0（归一化至 100），实际 {scale}"

    intra_blind = dojo.build_dojo_intraday(st, store, md)
    assert intra_blind["ok"] is True and intra_blind["blind"] is True and intra_blind["revealed"] is False
    auc_blind = intra_blind["auction"]
    assert len(auc_blind) == len(raw_auc_0920)
    assert all("09:15:00" <= str(a["t"]).split(" ")[-1] <= "09:20:00" for a in auc_blind)
    assert float(auc_blind[0]["price"]) == pytest.approx(round(raw_px0 * scale, 2), abs=0.05)
    assert abs(float(auc_blind[0]["price"]) - raw_px0) > 20.0, "双盲竞价价格未缩放"

    d8_iso = f"{d8_300059[:4]}-{d8_300059[4:6]}-{d8_300059[6:8]}"
    payload_no_uid = {k: v for k, v in intra_blind.items() if k != "uid"}
    blob = json.dumps(payload_no_uid, ensure_ascii=False)
    assert d8_300059 not in blob and d8_iso not in blob, "双盲分时/竞价响应泄露真实交易日"
    assert "300059" not in blob and "东方财富" not in blob, "双盲分时/竞价响应泄露真实标的"
    assert all(not str(a["t"]).startswith(d8_300059) for a in auc_blind)


# ============================================================ 3. 限价单不倒流撮合 + 挂单入队补撮合


def test_v3_limit_order_no_time_reversal_and_pending_fill_on_step(tmp_path: Path) -> None:
    """09:35 曾跌至 10.00，14:00 涨回 10.50 挂 10.10 限价买单：当刻 PENDING，14:15 跌破才成交。"""
    store, md, dates = _build_dojo_env(tmp_path)
    target_d8 = dates[22]
    prev_d8 = dates[21]
    ts_code = "002428.SZ"

    # 把 002428.SZ 昨日收盘设为 10.20（±10% 涨跌停 9.18~11.22），确保 10.00/10.10/10.50 全在有效价格带内
    conn = md.ctx.db_read("track_pool.db")
    try:
        conn.execute("UPDATE kline SET open=10.10, high=10.30, low=10.05, close=10.20 WHERE ts_code=? AND trade_date=?", (ts_code, prev_d8))
        conn.execute("UPDATE kline SET open=10.20, high=10.60, low=10.00, close=10.08 WHERE ts_code=? AND trade_date=?", (ts_code, target_d8))
        conn.commit()
    finally:
        conn.close()

    d1m = md._get_parquet_dir("tdx_1m")  # noqa: SLF001
    assert d1m is not None
    _write_1m_parquet(
        d1m,
        ts_code,
        target_d8,
        [
            (931, 10.20, 10.28, 10.15, 10.22, 4000.0),
            (935, 10.18, 10.20, 10.00, 10.02, 8000.0),  # 早盘深探 10.00
            (1400, 10.48, 10.55, 10.45, 10.50, 6000.0),  # 14:00 涨回 10.50
            (1405, 10.50, 10.52, 10.25, 10.30, 5000.0),  # 14:05 仍高于 10.10
            (1415, 10.30, 10.32, 10.05, 10.08, 9000.0),  # 14:15 跌破 10.10
        ],
    )

    sess = dojo.start_session(
        store,
        md,
        mode="intraday",
        blind=False,
        ts_code=ts_code,
        start_date=target_d8,
        initial_cash=100000.0,
    )
    uid = sess["uid"]

    # 推演到 14:00（此时全天 today_bar.low 已因 09:35 为 10.00，但当前分钟 low=10.45）
    dojo.step_session(uid, store, md, target_time="14:00:00")
    ord_res = dojo.place_dojo_order(
        uid,
        store,
        md,
        {"side": "BUY", "qty": 500, "order_type": "limit", "price": 10.10},
    )
    assert ord_res["ok"] is True
    assert ord_res["status"] == "PENDING", f"14:00 现价 10.50 挂 10.10 买单不得倒流成交: {ord_res}"
    assert ord_res["session"]["position"] is None
    assert len(ord_res["session"]["pending_orders"]) == 1
    st_1400 = store.get_universe(uid)
    assert st_1400 is not None and st_1400["frozen_cash"] == pytest.approx(5050.0, abs=0.05)

    # 推演到 14:05（low=10.25 > 10.10）：仍保持 PENDING
    s_1405 = dojo.step_session(uid, store, md, target_time="14:05:00")
    assert len(s_1405["session"]["pending_orders"]) == 1
    assert s_1405["session"]["position"] is None
    assert not any(ev.get("type") == "pending_filled" for ev in s_1405["events"])

    # 推演到 14:15（low=10.05 <= 10.10）：精准触发补撮合成交并解冻资金
    s_1415 = dojo.step_session(uid, store, md, target_time="14:15:00")
    filled_evs = [ev for ev in s_1415["events"] if ev.get("type") == "pending_filled"]
    assert len(filled_evs) == 1, f"14:15 应准确补撮合成交，实际事件: {s_1415['events']}"
    assert len(s_1415["session"]["pending_orders"]) == 0
    assert s_1415["session"]["position"]["qty"] == 500
    assert float(filled_evs[0]["price"]) <= 10.10
    st_1415 = store.get_universe(uid)
    assert st_1415 is not None and st_1415["frozen_cash"] == 0.0
    _assert_accounting_consistent(st_1415, store.load_executions(uid), ts_code)


# ============================================================ 4. 无止损买入秒成交


def test_v3_no_stop_loss_buy_fills_immediately(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """道场与普通宇宙均支持不填 stop_loss_1r 秒成交，绝不再因 NO_STOP_LOSS 返回 needs_confirm=True。"""
    # A. 道场 HTTP 路由（甚至重仓 80% 也不拦截）
    dojo_dir = tmp_path / "dojo_nosl"
    dojo_dir.mkdir(parents=True, exist_ok=True)
    store_d, md_d, dates = _build_dojo_env(dojo_dir)
    app_d = FastAPI()
    app_d.include_router(sim_backend.register(md_d.ctx), prefix="/api/p/sim")
    cd = TestClient(app_d)

    s_res = cd.post(
        "/api/p/sim/dojo/start",
        json={"mode": "intraday", "blind": False, "ts_code": "300750.SZ", "start_date": dates[22], "initial_cash": 300000.0},
    )
    assert s_res.status_code == 200
    duid = s_res.json()["uid"]

    b_res = cd.post(
        f"/api/p/sim/dojo/{duid}/order",
        json={"side": "BUY", "position_pct": 0.8, "order_type": "market"},
    )
    assert b_res.status_code == 200
    body_d = b_res.json()
    assert body_d["ok"] is True
    assert body_d["needs_confirm"] is False
    assert body_d["status"] == "FILLED"
    assert "NO_STOP_LOSS" not in (body_d.get("discipline") or {}).get("flag_codes", [])

    # B. 普通模拟盘宇宙 HTTP 路由（不填 stop_loss_1r，交易时段正常仓位 20% 秒成交）
    from app.plugins.sim import matching as sim_matching  # noqa: PLC0415

    monkeypatch.setattr(
        sim_matching,
        "now_beijing",
        lambda: dt.datetime(2026, 12, 15, 10, 30, 0, tzinfo=dt.timezone(dt.timedelta(hours=8))),
    )
    univ_dir = tmp_path / "univ_nosl"
    univ_dir.mkdir(parents=True, exist_ok=True)
    ctx_u, _st_u, _md_u = _build_replay_fixture(univ_dir, monkeypatch)
    ctx_u.quotes = types.SimpleNamespace(
        order_quote=lambda code: {
            "code": code,
            "last": 100.0,
            "pre_close": 99.0,
            "limit_up": 108.9,
            "limit_down": 89.1,
            "asks": [{"price": 100.0, "vol": 1000}],
            "bids": [{"price": 99.98, "vol": 1000}],
            "fresh": True,
            "src": "stub",
        }
    )
    app_u = FastAPI()
    app_u.include_router(sim_backend.register(ctx_u), prefix="/api/p/sim")
    cu = TestClient(app_u)

    u_res = cu.post("/api/p/sim/universes", json={"name": "无止损直出测试", "mode": "live_paper", "initial_cash": 200000.0})
    assert u_res.status_code == 200
    uuid_u = u_res.json()["universe"]["uid"]

    u_buy = cu.post(
        f"/api/p/sim/universe/{uuid_u}/order",
        json={"ts_code": "000858.SZ", "side": "BUY", "qty": 300, "order_type": "market"},
    )
    assert u_buy.status_code == 200
    body_u = u_buy.json()
    assert body_u["ok"] is True
    assert body_u["needs_confirm"] is False
    assert body_u["status"] == "FILLED"
    assert "NO_STOP_LOSS" not in (body_u.get("discipline") or {}).get("flag_codes", [])


# ============================================================ 5. 恐慌度全时段边界压测


def test_v3_panic_all_session_boundaries_and_flat_freeze(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """全链路 /api/panic 压测：09:10 closed、10:30 live(<=10:30)、14:59 无 flat 冻结畸变、15:00 close 精确 3 维。"""
    saved_hooks = dict(contract._HOOKS)  # noqa: SLF001
    tok = sim_clock.set_sim_context(sim_clock.LIVE_CONTEXT)
    try:
        _isolate_full_app_dirs(tmp_path, monkeypatch)
        app = core_main.create_app()
        client = TestClient(app)

        # 选取 panic_breadth.json 中近期已完成且在真机 TDX 1m 留存窗口内的交易日（取倒数第2或最新已完成日，保证 campaign_days=2 始终有足够样本且不随自然日滑出 1m 窗口）
        pb_doc = json.loads(paths.panel_path("panic_breadth").read_text(encoding="utf-8"))
        pb_series = [
            r for r in (pb_doc.get("series") or [])
            if isinstance(r, dict) and r.get("date") and r.get("panic") is not None and r.get("limit_down") is not None
        ]
        assert pb_series, "panic_breadth.json 缺少有效历史序列"
        target_row = pb_series[-2] if len(pb_series) >= 2 else pb_series[-1]
        target_d8 = str(target_row["date"])

        r_start = client.post(
            "/api/p/sim/replay/start",
            json={"start_date": target_d8, "campaign_days": 2, "watchlist": ["300059.SZ"]},
        )
        assert r_start.status_code == 200, r_start.text[:300]
        sid = r_start.json()["session"]["session_id"]

        try:
            # (a) 09:10:00 -> closed, intraday_series=[], trade_date < target_d8
            p_0910 = client.get(
                "/api/panic",
                headers={"X-Sim-Session": sid, "X-Sim-Date": target_d8, "X-Sim-Time": "09:10:00"},
            )
            assert p_0910.status_code == 200, p_0910.text[:300]
            b_0910 = p_0910.json()
            assert b_0910["ok"] is True
            assert b_0910["mode"] == "closed"
            assert b_0910["intraday_series"] == []
            assert str(b_0910["trade_date"]) < target_d8

            # (b) 10:30:00 -> live, intraday_series 逐分钟到 10:30, limit_down 为 None
            p_1030 = client.get(
                "/api/panic",
                headers={"X-Sim-Session": sid, "X-Sim-Date": target_d8, "X-Sim-Time": "10:30:00"},
            )
            assert p_1030.status_code == 200, p_1030.text[:300]
            b_1030 = p_1030.json()
            assert b_1030["ok"] is True and b_1030["mode"] == "live" and b_1030["trade_date"] == target_d8
            ser_1030 = b_1030["intraday_series"]
            assert len(ser_1030) >= 55, f"10:30 应有 ~60 根分钟点，实际 {len(ser_1030)}"
            assert ser_1030[0]["t"] == "09:31" and ser_1030[-1]["t"] == "10:30"
            assert all(str(pt["t"]) <= "10:30" for pt in ser_1030)
            assert all(pt["limit_down"] is None and pt["limit_down_pct"] is None for pt in ser_1030)
            ld_1030 = next(it for it in b_1030["items"] if it["key"] == "limit_down")
            assert ld_1030["value"] is None and ld_1030["count"] is None

            # (c) 14:59:00 -> live，严检无 14:58–14:59 flat 冻结导致的 up_pct 畸变（如飙到 95%+）
            p_1459 = client.get(
                "/api/panic",
                headers={"X-Sim-Session": sid, "X-Sim-Date": target_d8, "X-Sim-Time": "14:59:00"},
            )
            assert p_1459.status_code == 200, p_1459.text[:300]
            b_1459 = p_1459.json()
            assert b_1459["ok"] is True and b_1459["mode"] == "live"
            ser_1459 = b_1459["intraday_series"]
            assert ser_1459[-1]["t"] == "14:59"
            pt_1457 = next((pt for pt in ser_1459 if pt["t"] == "14:57"), None)
            pt_1459 = ser_1459[-1]
            assert pt_1457 is not None
            assert abs(float(pt_1459["up_pct"]) - float(pt_1457["up_pct"])) < 8.0, (
                f"14:59 疑似发生 flat 冻结畸变: 14:57={pt_1457['up_pct']}% vs 14:59={pt_1459['up_pct']}%"
            )
            assert float(pt_1459["up_pct"]) < 95.0
            ld_1459 = next(it for it in b_1459["items"] if it["key"] == "limit_down")
            assert ld_1459["value"] is None and ld_1459["count"] is None

            # (d) 15:00:00 -> close 精确 3 维（含真实 limit_down 计数与占比）+ 完整分时至 15:00
            p_1500 = client.get(
                "/api/panic",
                headers={"X-Sim-Session": sid, "X-Sim-Date": target_d8, "X-Sim-Time": "15:00:00"},
            )
            assert p_1500.status_code == 200, p_1500.text[:300]
            b_1500 = p_1500.json()
            assert b_1500["ok"] is True and b_1500["mode"] == "close" and b_1500["trade_date"] == target_d8
            ld_1500 = next(it for it in b_1500["items"] if it["key"] == "limit_down")
            up_1500 = next(it for it in b_1500["items"] if it["key"] == "up_ratio")
            med_1500 = next(it for it in b_1500["items"] if it["key"] == "median")
            assert ld_1500["count"] == target_row["limit_down"]
            assert ld_1500["value"] is not None
            assert up_1500["value"] is not None and med_1500["value"] is not None
            assert b_1500["value"] == pytest.approx(float(target_row["panic"]), abs=0.05)
            assert b_1500["intraday_series"][-1]["t"] == "15:00"
            # 确认历史日序列绝无 > target_d8 的未来日
            assert all(str(r.get("date") or "") <= target_d8 for r in (b_1500.get("series") or []))
        finally:
            client.post("/api/p/sim/replay/stop", json={"session_id": sid})
    finally:
        sim_clock.reset_sim_context(tok)
        contract._HOOKS.clear()  # noqa: SLF001
        contract._HOOKS.update(saved_hooks)  # noqa: SLF001


# ============================================================ 6. 时间边界与并发破坏


def test_v3_time_boundaries_deprecated_split_and_concurrent_step_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同日倒退、午休 12:15、废弃 mode='split' 与多线程并发 /step + /order 破坏压测。"""
    dojo_cdir = tmp_path / "conc_dojo"
    dojo_cdir.mkdir(parents=True, exist_ok=True)
    store, md, dates = _build_dojo_env(dojo_cdir)
    target_d8 = dates[22]
    ts_code = "300750.SZ"
    d1m = md._get_parquet_dir("tdx_1m")  # noqa: SLF001
    assert d1m is not None
    # 生成 09:31..10:15 连续 45 根 1m bar，支撑并发多线程 /step + /order
    m_rows = []
    for i in range(45):
        total_m = 9 * 60 + 31 + i
        hm = (total_m // 60) * 100 + (total_m % 60)
        px = round(275.0 + (i % 7) * 0.5, 2)
        m_rows.append((hm, px - 0.3, px + 0.6, px - 0.6, px, 12000.0))
    _write_1m_parquet(d1m, ts_code, target_d8, m_rows)

    app = FastAPI()
    app.include_router(sim_backend.register(md.ctx), prefix="/api/p/sim")
    client = TestClient(app)

    # A. 传入已废弃 mode="split" 与 train_view="split" -> 均自动规范化且绝不返回 "split"
    r_sp = client.post(
        "/api/p/sim/dojo/start",
        json={"mode": "split", "train_view": "split", "blind": False, "ts_code": ts_code, "start_date": target_d8, "start_time": "12:15:00"},
    )
    assert r_sp.status_code == 200, r_sp.text[:200]
    sp_sess = r_sp.json()["session"]
    assert sp_sess["train_mode"] != "split" and sp_sess["train_view"] != "split"
    assert sp_sess["t_plus_zero"] is True
    assert sp_sess["sim_time"] == "13:00:00", f"开局午休 12:15 应钳位至 13:00:00，实际 {sp_sess['sim_time']}"

    # B. 道场午休 12:15 钳位 & 同日倒退拦截
    r_tb = client.post(
        "/api/p/sim/dojo/start",
        json={"mode": "intraday", "blind": False, "ts_code": ts_code, "start_date": target_d8, "initial_cash": 500000.0},
    )
    assert r_tb.status_code == 200
    tb_uid = r_tb.json()["uid"]

    s_noon1 = client.post(f"/api/p/sim/dojo/{tb_uid}/step", json={"target_time": "12:15:00"})
    assert s_noon1.status_code == 200 and s_noon1.json()["session"]["sim_time"] == "11:30:00"
    s_noon2 = client.post(f"/api/p/sim/dojo/{tb_uid}/step", json={"target_time": "12:15:00"})
    assert s_noon2.status_code == 200 and s_noon2.json()["session"]["sim_time"] == "13:00:00"
    s_back = client.post(f"/api/p/sim/dojo/{tb_uid}/step", json={"target_time": "09:35:00"})
    assert s_back.status_code == 200 and s_back.json()["session"]["sim_time"] == "13:00:00"

    # C. 时光机午休 12:15 钳位 & 同日倒退拦截
    rep_cdir = tmp_path / "conc_replay"
    rep_cdir.mkdir(parents=True, exist_ok=True)
    ctx_r, _st_r, _md_r = _build_replay_fixture(rep_cdir, monkeypatch)
    app_r = FastAPI()
    app_r.include_router(sim_backend.register(ctx_r), prefix="/api/p/sim")
    cr = TestClient(app_r)
    rs = cr.post("/api/p/sim/replay/start", json={"start_date": "20250122", "campaign_days": 2, "watchlist": ["000858.SZ"]})
    assert rs.status_code == 200
    rsid = rs.json()["session"]["session_id"]
    rn1 = cr.post("/api/p/sim/replay/step", json={"session_id": rsid, "target_time": "12:15:00", "ignore_breakpoints": True})
    assert rn1.status_code == 200 and rn1.json()["session"]["as_of_time"] == "11:30:00"
    rn2 = cr.post("/api/p/sim/replay/step", json={"session_id": rsid, "target_time": "12:15:00", "ignore_breakpoints": True})
    assert rn2.status_code == 200 and rn2.json()["session"]["as_of_time"] == "13:00:00"
    rback = cr.post("/api/p/sim/replay/step", json={"session_id": rsid, "target_time": "09:35:00", "ignore_breakpoints": True})
    assert rback.status_code == 200 and rback.json()["session"]["as_of_time"] == "13:00:00"
    cr.post("/api/p/sim/replay/stop", json={"session_id": rsid})

    # D. 多线程并发破坏：同时对同一道场 uid 疯狂并发 /step (+1m) + /order (BUY 100 / SELL 100)
    r_c = client.post(
        "/api/p/sim/dojo/start",
        json={"mode": "intraday", "blind": False, "ts_code": ts_code, "start_date": target_d8, "initial_cash": 2000000.0},
    )
    assert r_c.status_code == 200
    cuid = r_c.json()["uid"]
    # 先买 500 股底仓，确保并发期间 BUY 与 SELL 都有机会成交
    seed_b = client.post(f"/api/p/sim/dojo/{cuid}/order", json={"side": "BUY", "qty": 500, "order_type": "market"})
    assert seed_b.status_code == 200 and seed_b.json()["status"] == "FILLED"

    n_workers = 12
    barrier = threading.Barrier(n_workers)
    errors: list[str] = []
    results: list[tuple[str, int, Any]] = []
    res_lock = threading.Lock()

    def _worker(idx: int) -> None:
        try:
            barrier.wait(timeout=10.0)
            if idx % 3 == 0:
                resp = client.post(f"/api/p/sim/dojo/{cuid}/step", json={"minutes": 1})
                tag = "step"
            elif idx % 3 == 1:
                resp = client.post(f"/api/p/sim/dojo/{cuid}/order", json={"side": "BUY", "qty": 100, "order_type": "market"})
                tag = "buy"
            else:
                resp = client.post(f"/api/p/sim/dojo/{cuid}/order", json={"side": "SELL", "qty": 100, "order_type": "market"})
                tag = "sell"
            with res_lock:
                results.append((tag, resp.status_code, resp.json() if resp.status_code == 200 else resp.text[:160]))
        except Exception as exc:  # noqa: BLE001
            with res_lock:
                errors.append(f"worker-{idx}: {type(exc).__name__}: {exc}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as pool:
        futs = [pool.submit(_worker, i) for i in range(n_workers)]
        for f in futs:
            f.result()

    assert errors == [], f"多线程并发出现异常: {errors}"
    assert len(results) == n_workers
    bad_http = [r for r in results if r[1] != 200]
    assert bad_http == [], f"多线程并发出现非 200 响应: {bad_http}"

    # 最关键破坏性校验：并发结束后，磁盘 state.json 账本必须与 executions.jsonl 逐笔精确一致（严防丢更新/幻影仓位！）
    st_final = store.get_universe(cuid)
    assert st_final is not None
    execs_final = store.load_executions(cuid)
    assert st_final["sim_time"] >= "09:35:00", f"并发步进后时间未前进（4次+1m应>=09:35）: {st_final['sim_time']}"
    _assert_accounting_consistent(st_final, execs_final, ts_code)

    # E. 时光机多线程并发破坏：并发 /replay/step + /universe/{sid}/order 不得丢步或账本漂移
    rs2 = cr.post(
        "/api/p/sim/replay/start",
        json={"start_date": "20250122", "campaign_days": 2, "watchlist": ["000858.SZ"], "initial_cash": 2000000.0},
    )
    assert rs2.status_code == 200
    rsid2 = rs2.json()["session"]["session_id"]
    cr.post("/api/p/sim/replay/step", json={"session_id": rsid2, "target_time": "09:35:00", "ignore_breakpoints": True})
    try:
        r_workers = 8
        r_bar = threading.Barrier(r_workers)
        r_errs: list[str] = []
        r_res: list[tuple[str, int]] = []
        r_lock = threading.Lock()

        def _r_worker(idx: int) -> None:
            try:
                r_bar.wait(timeout=10.0)
                if idx % 2 == 0:
                    resp = cr.post("/api/p/sim/replay/step", json={"session_id": rsid2, "delta_min": 1, "ignore_breakpoints": True})
                    tag = "r_step"
                else:
                    resp = cr.post(
                        f"/api/p/sim/universe/{rsid2}/order",
                        json={"ts_code": "000858.SZ", "side": "BUY", "qty": 100, "order_type": "market"},
                    )
                    tag = "r_buy"
                with r_lock:
                    r_res.append((tag, resp.status_code))
            except Exception as exc:  # noqa: BLE001
                with r_lock:
                    r_errs.append(f"rworker-{idx}: {type(exc).__name__}: {exc}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=r_workers) as pool:
            for f in [pool.submit(_r_worker, i) for i in range(r_workers)]:
                f.result()

        assert r_errs == [], f"时光机并发异常: {r_errs}"
        assert all(code == 200 for _, code in r_res), f"时光机并发非 200: {r_res}"
        st_r_fin = _st_r.get_universe(rsid2)
        assert st_r_fin is not None
        assert st_r_fin["sim_time"] >= "09:39:00", f"时光机并发步进丢步: {st_r_fin['sim_time']}"
        _assert_accounting_consistent(st_r_fin, _st_r.load_executions(rsid2), "000858.SZ")
    finally:
        cr.post("/api/p/sim/replay/stop", json={"session_id": rsid2})
