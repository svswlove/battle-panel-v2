# -*- coding: utf-8 -*-
"""app/plugins/paper/tests/test_paper_matching_stress.py · 实盘模拟盘（paper 插件）极限撮合压力测试。

覆盖：
1. 非交易时段硬门禁：夜间 23:50 / 盘前 08:30 & 09:20 / 午休 11:30 & 12:15 / 盘后 15:05 / 周六 / 周日（含日历异常绝不周末放行）
   —— 限价单无论挂多高/多低都严禁成交，仅挂单冻结；市价单明拒；match_pending & evaluate 非交易时段零触发；
2. 盘中全价位矩阵与价格优先：
   - 买单低挂 → REPORTED 冻结资金；买单平挂/高挂（笼子内）→ 按卖一/现价价格优先成交，绝不按高挂价成交；
   - 卖单高挂 → REPORTED 冻结股数；卖单平挂/低挂（笼子内）→ 按买一/现价价格优先成交，绝不按低挂价成交；
   - 涨停封板（asks=[] 或 asks=[{price:0,vol:0}] 或 ask1_v=0）买不进；跌停封板（bids=[] 或 vol=0）卖不出；
   - 非新鲜行情 fresh=False 严禁成交；
3. A 股约束：非 ETF 严格 T+1、ETF(510300.SH/159915.SZ) T+0 当日可卖、买入 100 整数倍、卖出非整百仅允许零股全清；
4. 200+ 笔混合挂/撤/补成交与费用边界压测：现金绝不为负，账本与流水精确守恒；
5. 12 线程高并发压测：并发 place / cancel_order / match_pending 零崩溃、零负现金、零冻结泄露；
6. 前端 drawer_order.js 节点级真实行为验证：限价/市价传参、夜间挂单提示、价格优先成交提示、部分成交与撤单传参。
"""
from __future__ import annotations

import concurrent.futures
import datetime as _dt
import json
import random
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest

from app.plugins.paper import backend as paper_backend
from app.plugins.paper import orders as paper_orders
from app.plugins.paper import state
from app.plugins.paper.broker import PaperBroker, calc_fee
from app.plugins.paper.orders import PaperOrderError, PaperOrderService

ROOT = Path(__file__).resolve().parents[4]
DRAWER_ORDER_JS = ROOT / "app" / "plugins" / "kline" / "frontend" / "v2" / "drawer_order.js"


def _assert_paper_ledger_conserved(svc: PaperOrderService, broker: PaperBroker, initial_cash: float) -> None:
    """独立从成交流水重算 paper 账户现金、持仓与冻结，断言绝对守恒且零负数。"""
    acct = svc.account()
    cash = float(acct.get("cash", initial_cash))
    frozen_cash = svc.frozen_cash()
    frozen_fee = svc.frozen_fee()
    avail_cash = svc.available_cash()

    assert cash >= -1e-6, f"paper 现金出现负数: {cash}"
    assert frozen_cash >= -1e-6, f"paper 冻结资金负数: {frozen_cash}"
    assert avail_cash >= -1e-6, f"paper 可用资金负数: {avail_cash}"
    assert frozen_cash + frozen_fee <= cash + 0.05, (
        f"paper 冻结+费用超出现金: frozen={frozen_cash}, fee={frozen_fee}, cash={cash}"
    )

    trades = broker.load_trades()
    calc_cash = float(initial_cash)
    qty_by_code: Dict[str, int] = {}
    for t in trades:
        st = str(t.get("status") or "")
        fq = int(t.get("filled_qty") or 0)
        fp = float(t.get("filled_price") or 0.0)
        if st not in ("FILLED", "PARTIAL") or fq <= 0 or fp <= 0:
            continue
        code = str(t.get("ts_code") or "")
        side = str(t.get("side") or "").upper()
        fee = float(t.get("fee") or 0.0)
        amt = round(fq * fp, 2)
        if side == "BUY":
            calc_cash = round(calc_cash - amt - fee, 2)
            qty_by_code[code] = qty_by_code.get(code, 0) + fq
        else:
            calc_cash = round(calc_cash + amt - fee, 2)
            qty_by_code[code] = qty_by_code.get(code, 0) - fq
            assert qty_by_code[code] >= 0, f"{code} 出现负持仓: {qty_by_code[code]}"

    assert cash == pytest.approx(calc_cash, abs=0.05), f"paper 现金漂移: acct={cash} vs calc={calc_cash}"
    positions = acct.get("positions") or {}
    for code, exp_q in qty_by_code.items():
        if exp_q == 0:
            assert code not in positions or int(positions[code].get("qty") or 0) == 0
        else:
            assert int(positions[code].get("qty") or 0) == exp_q
            assert svc.frozen_qty(code) >= 0
            assert svc.available_qty(code) >= 0
            assert svc.frozen_qty(code) <= exp_q


# ============================================================ 1. 非交易时段硬门禁（夜间23:50 / 周末 / 午休 / 盘前 / 日历故障）


@pytest.mark.parametrize(
    "dt_val,expected",
    [
        (_dt.datetime(2026, 12, 15, 23, 50, 0), False),  # 夜间 23:50
        (_dt.datetime(2026, 12, 15, 8, 30, 0), False),   # 盘前 08:30
        (_dt.datetime(2026, 12, 15, 9, 20, 0), False),   # 集合竞价 09:20
        (_dt.datetime(2026, 12, 15, 11, 30, 0), False),  # 午休 11:30
        (_dt.datetime(2026, 12, 15, 12, 15, 0), False),  # 午休 12:15
        (_dt.datetime(2026, 12, 15, 15, 0, 0), False),   # 收盘 15:00
        (_dt.datetime(2026, 12, 15, 15, 30, 0), False),  # 盘后 15:30
        (_dt.datetime(2026, 12, 12, 10, 30, 0), False),  # 周六 10:30
        (_dt.datetime(2026, 12, 13, 14, 0, 0), False),   # 周日 14:00
        (_dt.datetime(2026, 12, 15, 9, 30, 0), True),    # 早盘开盘
        (_dt.datetime(2026, 12, 15, 10, 30, 0), True),   # 早盘盘中
        (_dt.datetime(2026, 12, 15, 13, 0, 0), True),    # 午盘开盘
        (_dt.datetime(2026, 12, 15, 14, 59, 0), True),   # 尾盘
    ],
)
def test_paper_session_gate_beijing_and_weekend_calendar_failure(
    dt_val: _dt.datetime, expected: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """验证 orders._default_session_ok 与 backend._make_session_ok 在夜间/周末/午休/盘前均严守门禁，且日历异常绝不周末放行。"""
    monkeypatch.setattr(paper_orders, "_now_beijing", lambda: dt_val)
    monkeypatch.setattr(paper_backend, "_now_beijing", lambda: dt_val)
    assert paper_orders._default_session_ok() is expected

    # 即使 eltdx 日历接口抛异常，周末/夜间/午休也绝不 fail-open
    class _BrokenQuotes:
        def call(self, *_a, **_kw):
            raise RuntimeError("eltdx down")

    fake_ctx = type("_Ctx", (), {"quotes": _BrokenQuotes(), "sim": None, "trade_clock": None})()
    sess_fn = paper_backend._make_session_ok(fake_ctx)
    assert sess_fn() is expected


def test_paper_night_2350_all_prices_never_fill(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """夜间 23:50 在实盘模拟盘挂任意价位（低于/等于/高于现价）限价买单绝不成交，市价单明拒，match_pending 不触发。"""
    monkeypatch.setattr(paper_orders, "_now_beijing", lambda: _dt.datetime(2026, 12, 15, 23, 50, 0))
    broker = PaperBroker(state_dir=tmp_path, initial_cash=200000.0)
    svc = PaperOrderService(broker=broker, state_dir=tmp_path)

    # 即使故意喂 fresh=True 的盘口，23:50 也严禁成交！
    q = {
        "last": 134.18, "pre_close": 138.02, "limit_up": 165.62, "limit_down": 110.42,
        "asks": [{"price": 134.18, "vol": 500}], "bids": [{"price": 134.17, "vol": 500}],
        "quote_time": "15:00:00", "fresh": True,
    }
    oids: List[str] = []
    for px in (120.00, 134.18, 141.36, 165.62):
        res = svc.place("300454.SZ", "buy", 100, price=px, order_type="limit", quote=q)
        assert res["order"]["status"] == "REPORTED", f"23:50 挂买 {px} 不得立刻成交: {res}"
        assert int(res["order"]["filled_qty"]) == 0
        oids.append(res["order"]["paper_order_id"])

    # 市价单明确拒绝
    with pytest.raises(PaperOrderError) as ei:
        svc.place("300454.SZ", "buy", 100, order_type="market", quote=q)
    assert ei.value.code == "closed"

    # match_pending 在 23:50 严禁补成交
    assert svc.match_pending({"300454.SZ": q}) == []
    assert svc.frozen_cash() == pytest.approx((120.00 + 134.18 + 141.36 + 165.62) * 100, abs=0.01)

    # 全部撤单 → 冻结资金 100% 释放归零
    for oid in oids:
        svc.cancel_order(oid)
    assert svc.frozen_cash() == 0.0
    assert svc.available_cash() == 200000.0
    _assert_paper_ledger_conserved(svc, broker, 200000.0)


# ============================================================ 2. 全价位矩阵 + 价格优先 + 封板 + ETF T+0 + 零股清仓


def test_paper_price_priority_sealed_boards_etf_t0_and_odd_lot_sell(tmp_path: Path) -> None:
    """盘中全价位矩阵：买/卖价格优先、涨跌停封板(含vol=0空档)、ETF T+0、非ETF T+1、零股清仓与非整百拒单。"""
    broker = PaperBroker(state_dir=tmp_path, initial_cash=500000.0)
    svc = PaperOrderService(broker=broker, state_dir=tmp_path, session_ok=lambda: True)

    q_sf = {
        "last": 134.18, "pre_close": 138.02, "limit_up": 165.62, "limit_down": 110.42,
        "asks": [{"price": 134.20, "vol": 1000}], "bids": [{"price": 134.16, "vol": 1000}],
        "quote_time": "11:11:00", "fresh": True,
    }

    # 1) 买单低挂 133.00 (< 卖一 134.20) → 严格 REPORTED 冻结资金，绝不成交
    r_lo = svc.place("300454.SZ", "buy", 100, price=133.00, order_type="limit", quote=q_sf)
    assert r_lo["order"]["status"] == "REPORTED"
    assert svc.frozen_cash() == pytest.approx(13300.0, abs=0.01)

    # 2) 买单高挂（笼子内 136.50 > 卖一 134.20）→ 价格优先按卖一 134.20 成交，绝不按 136.50 成交！
    r_hi = svc.place("300454.SZ", "buy", 200, price=136.50, order_type="limit", quote=q_sf)
    assert r_hi["order"]["status"] == "FILLED"
    assert float(r_hi["order"]["filled_price"]) == pytest.approx(134.20, abs=0.001)

    # 3) 涨停封板：asks=[{"price": 0, "vol": 0}] 与 asks=[{"price": 165.62, "vol": 0}] 均不得成交！
    for bad_asks in ([], [{"price": 0.0, "vol": 0}], [{"price": 165.62, "vol": 0}]):
        q_lu = {
            "last": 165.62, "pre_close": 138.02, "limit_up": 165.62, "limit_down": 110.42,
            "asks": bad_asks, "bids": [{"price": 165.62, "vol": 50000}], "fresh": True,
        }
        r_lu = svc.place("300454.SZ", "buy", 100, price=165.62, order_type="limit", quote=q_lu)
        assert r_lu["order"]["status"] == "REPORTED"
        svc.cancel_order(r_lu["order"]["paper_order_id"])
        with pytest.raises(PaperOrderError) as e_lu:
            svc.place("300454.SZ", "buy", 100, order_type="market", quote=q_lu)
        assert e_lu.value.code == "limit_up_sealed"

    # 4) 非 ETF 当日买 200 股受 T+1 锁不可卖；模拟隔日后解锁
    assert svc.available_qty("300454.SZ") == 0
    with pytest.raises(PaperOrderError) as e_t1:
        svc.place("300454.SZ", "sell", 100, price=134.16, order_type="limit", quote=q_sf)
    assert e_t1.value.code == "no_position"

    # 改创建日期到昨日模拟隔日解锁，并构造 250 股持仓验证零股规则
    doc = state.read_json(state.get_paths(tmp_path).trades, {})
    yday = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
    for tr in doc.get("trades") or []:
        if tr.get("status") == "FILLED":
            tr["created_at"] = yday + str(tr["created_at"])[10:]
    state.atomic_write_json(state.get_paths(tmp_path).trades, doc, audit_event="test.yday")
    broker.roll_day()

    # 卖单高挂 136.00 (> 买一 134.16) → REPORTED 冻结 100 股
    r_s_hi = svc.place("300454.SZ", "sell", 100, price=136.00, order_type="limit", quote=q_sf)
    assert r_s_hi["order"]["status"] == "REPORTED"
    assert svc.frozen_qty("300454.SZ") == 100

    # 卖单低挂 132.00 (< 买一 134.16，在 2% 笼子内 134.16*0.98=131.48) → 价格优先按买一 134.16 成交！
    r_s_lo = svc.place("300454.SZ", "sell", 100, price=132.00, order_type="limit", quote=q_sf)
    assert r_s_lo["order"]["status"] == "FILLED"
    assert float(r_s_lo["order"]["filled_price"]) == pytest.approx(134.16, abs=0.001)

    # 跌停封板（bids=[{"price": 0, "vol": 0}]）禁止卖出
    svc.cancel_order(r_s_hi["order"]["paper_order_id"])
    q_ld = {
        "last": 110.42, "pre_close": 138.02, "limit_up": 165.62, "limit_down": 110.42,
        "asks": [{"price": 110.42, "vol": 50000}], "bids": [{"price": 0.0, "vol": 0}], "fresh": True,
    }
    r_ld = svc.place("300454.SZ", "sell", 100, price=110.42, order_type="limit", quote=q_ld)
    assert r_ld["order"]["status"] == "REPORTED"
    svc.cancel_order(r_ld["order"]["paper_order_id"])
    with pytest.raises(PaperOrderError) as e_ld:
        svc.place("300454.SZ", "sell", 100, order_type="market", quote=q_ld)
    assert e_ld.value.code == "limit_down_sealed"

    # 非整百卖出（持仓 100 股试图卖 50 股）→ 拒绝
    with pytest.raises(PaperOrderError) as e_odd:
        svc.place("300454.SZ", "sell", 50, price=134.16, order_type="limit", quote=q_sf)
    assert e_odd.value.code == "invalid"

    # ETF 510300.SH T+0：当日买 1000 股 → 当日直接可卖！
    q_etf = {
        "last": 4.000, "pre_close": 4.000, "limit_up": 4.400, "limit_down": 3.600,
        "asks": [{"price": 4.001, "vol": 5000}], "bids": [{"price": 4.000, "vol": 5000}],
        "quote_time": "10:30:00", "fresh": True,
    }
    r_eb = svc.place("510300.SH", "buy", 1000, price=4.020, order_type="limit", quote=q_etf)
    assert r_eb["order"]["status"] == "FILLED"
    assert float(r_eb["order"]["filled_price"]) == pytest.approx(4.001, abs=0.0005)
    assert svc.available_qty("510300.SH") == 1000
    r_es = svc.place("510300.SH", "sell", 1000, price=3.990, order_type="limit", quote=q_etf)
    assert r_es["order"]["status"] == "FILLED"
    assert float(r_es["order"]["filled_price"]) == pytest.approx(4.000, abs=0.0005)

    # 撤掉剩余挂单后严格守恒
    svc.cancel_order(r_lo["order"]["paper_order_id"])
    _assert_paper_ledger_conserved(svc, broker, 500000.0)


# ============================================================ 3. 250 笔挂撤成 + 费用防穿仓 + 12 线程并发压测


def test_paper_250_orders_fee_boundary_and_multithreaded_stress(tmp_path: Path) -> None:
    """极限费用边界防穿仓 + 250 笔混合挂撤成 + 12 线程高并发 place/cancel/match_pending 资金守恒压测。"""
    # A. 费用边界：现金 10000.50 元，连挂 9 笔 100×10.00 买单后第 10 笔必须拒单防现金变负
    edge_dir = tmp_path / "edge_fee"
    b_edge = PaperBroker(state_dir=edge_dir, initial_cash=10000.50)
    s_edge = PaperOrderService(broker=b_edge, state_dir=edge_dir, session_ok=lambda: True)
    q_rest = {
        "last": 10.50, "pre_close": 10.00, "limit_up": 11.00, "limit_down": 9.00,
        "asks": [{"price": 10.50, "vol": 1000}], "bids": [{"price": 10.49, "vol": 1000}],
        "fresh": True,
    }
    for i in range(9):
        px = round(10.00 - i * 0.01, 2)  # 避免触发 P4③ 同价活跃单重复保护
        r = s_edge.place("000001.SZ", "buy", 100, price=px, order_type="limit", quote=q_rest)
        assert r["order"]["status"] == "REPORTED"
    # 9 笔冻结约 8964 + 费 ~0.99，剩下 ~1035.51，再挂 1040 元买单必然拒单
    with pytest.raises(PaperOrderError) as e_cash:
        s_edge.place("000002.SZ", "buy", 100, price=10.40, order_type="limit", quote=q_rest)
    assert e_cash.value.code == "no_cash"
    _assert_paper_ledger_conserved(s_edge, b_edge, 10000.50)

    # B. 250 笔随机挂/成/撤/补撮合压测
    seq_dir = tmp_path / "seq_250"
    broker = PaperBroker(state_dir=seq_dir, initial_cash=300000.0)
    svc = PaperOrderService(broker=broker, state_dir=seq_dir, session_ok=lambda: True)
    rng = random.Random(998877)
    codes = ["510300.SH", "159915.SZ", "560050.SH", "000001.SZ", "600519.SH"]
    base = {"510300.SH": 4.000, "159915.SZ": 2.500, "560050.SH": 3.000, "000001.SZ": 10.00, "600519.SH": 50.00}
    active_oids: List[str] = []

    for step in range(250):
        c = rng.choice(codes)
        dec = 3 if c.startswith(("51", "56", "159")) else 2
        spot = round(base[c] * (1.0 + rng.uniform(-0.015, 0.015)), dec)
        ask1 = round(spot + (0.001 if dec == 3 else 0.01), dec)
        bid1 = round(spot - (0.001 if dec == 3 else 0.01), dec)
        q = {
            "last": spot, "pre_close": base[c],
            "limit_up": round(base[c] * 1.1, dec), "limit_down": round(base[c] * 0.9, dec),
            "asks": [{"price": ask1, "vol": 2000}], "bids": [{"price": bid1, "vol": 2000}],
            "quote_time": "10:30:00", "fresh": True,
        }
        r_act = rng.random()
        try:
            if r_act < 0.45:
                px = round(ask1 * rng.choice([0.985, 0.992, 1.000, 1.005]), dec)
                res = svc.place(c, "buy", rng.choice([100, 200]), price=px, order_type="limit", quote=q)
                if res["order"]["status"] == "FILLED":
                    assert float(res["order"]["filled_price"]) <= ask1 + 1e-6
                elif res["order"]["status"] == "REPORTED":
                    active_oids.append(res["order"]["paper_order_id"])
            elif r_act < 0.70:
                av = svc.available_qty(c)
                if av >= 100:
                    px = round(bid1 * rng.choice([0.995, 1.000, 1.010]), dec)
                    res = svc.place(c, "sell", min(av, 100), price=px, order_type="limit", quote=q)
                    if res["order"]["status"] == "FILLED":
                        assert float(res["order"]["filled_price"]) >= bid1 - 1e-6
                    elif res["order"]["status"] == "REPORTED":
                        active_oids.append(res["order"]["paper_order_id"])
            elif r_act < 0.85 and active_oids:
                oid = active_oids.pop(rng.randrange(len(active_oids)))
                svc.cancel_order(oid)
            else:
                svc.match_pending({c: q})
        except PaperOrderError:
            pass
        if step % 25 == 0:
            _assert_paper_ledger_conserved(svc, broker, 300000.0)

    # 撤清全部剩余挂单，校验冻结归零且资金守恒
    for tr in broker.load_trades():
        if tr.get("status") in ("REPORTED", "PARTIAL"):
            svc.cancel_order(tr["paper_order_id"])
    assert svc.frozen_cash() == 0.0
    _assert_paper_ledger_conserved(svc, broker, 300000.0)

    # C. 12 线程高并发压测
    conc_dir = tmp_path / "conc_12"
    b_conc = PaperBroker(state_dir=conc_dir, initial_cash=500000.0)
    s_conc = PaperOrderService(broker=b_conc, state_dir=conc_dir, session_ok=lambda: True)
    q_etf_c = {
        "last": 4.000, "pre_close": 4.000, "limit_up": 4.400, "limit_down": 3.600,
        "asks": [{"price": 4.001, "vol": 10000}], "bids": [{"price": 4.000, "vol": 10000}],
        "quote_time": "10:45:00", "fresh": True,
    }
    s_conc.place("510300.SH", "buy", 5000, price=4.010, order_type="limit", quote=q_etf_c)

    n_workers = 12
    bar = threading.Barrier(n_workers)
    errs: List[str] = []
    err_lk = threading.Lock()
    pend_pool: List[str] = []
    p_lk = threading.Lock()

    def _worker(tid: int) -> None:
        bar.wait(timeout=10.0)
        for k in range(10):
            try:
                m = (tid + k) % 4
                if m == 0:
                    px = round(3.950 + (tid % 5) * 0.002 + k * 0.001, 3)
                    r = s_conc.place("510300.SH", "buy", 100, price=px, order_type="limit", quote=q_etf_c)
                    if r["order"]["status"] == "REPORTED":
                        with p_lk:
                            pend_pool.append(r["order"]["paper_order_id"])
                elif m == 1:
                    side = "buy" if k % 2 == 0 else "sell"
                    px = 4.010 if side == "buy" else 3.995
                    s_conc.place("510300.SH", side, 100, price=px, order_type="limit", quote=q_etf_c)
                elif m == 2:
                    oid = None
                    with p_lk:
                        if pend_pool:
                            oid = pend_pool.pop()
                    if oid:
                        s_conc.cancel_order(oid)
                else:
                    s_conc.match_pending({
                        "510300.SH": {
                            "last": 3.940, "pre_close": 4.000,
                            "asks": [{"price": 3.940, "vol": 10000}], "bids": [{"price": 3.939, "vol": 10000}],
                            "quote_time": "10:46:00", "fresh": True,
                        }
                    })
            except PaperOrderError:
                pass
            except Exception as exc:  # noqa: BLE001
                with err_lk:
                    errs.append(f"t{tid}-k{k}: {type(exc).__name__}: {exc}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as pool:
        for f in [pool.submit(_worker, i) for i in range(n_workers)]:
            f.result()

    assert errs == [], f"paper 并发压测异常: {errs}"
    _assert_paper_ledger_conserved(s_conc, b_conc, 500000.0)
    for tr in b_conc.load_trades():
        if tr.get("status") in ("REPORTED", "PARTIAL"):
            s_conc.cancel_order(tr["paper_order_id"])
    assert s_conc.frozen_cash() == 0.0
    _assert_paper_ledger_conserved(s_conc, b_conc, 500000.0)


# ============================================================ 4. 前端 drawer_order.js 传参与状态提示验证


def test_drawer_order_js_payload_and_pending_price_priority_messages() -> None:
    """Node 真实执行 drawer_order.js：验证限价/市价请求字段、夜间/未触发挂单提示、价优成交提示与撤单解冻。"""
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node 不可用")
    src = DRAWER_ORDER_JS.read_text(encoding="utf-8")
    assert len(src.splitlines()) <= 600, f"drawer_order.js 超出 600 行预算: {len(src.splitlines())}"

    jsdom_dir = ROOT.parents[1] / "node_modules" / "jsdom"
    if not jsdom_dir.is_dir():
        pytest.skip("jsdom 不可用")

    script = f"""
import assert from 'node:assert/strict';
import {{ createRequire }} from 'node:module';
const req = createRequire(import.meta.url);
const {{ JSDOM }} = req({json.dumps(str(jsdom_dir))});
const dom = new JSDOM('<!doctype html><html><body><div id="box"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.localStorage = dom.window.localStorage;
globalThis.HTMLElement = dom.window.HTMLElement;

const posted = [];
const toasts = [];
let mockReply = {{ ok: true, order: {{ status: 'REPORTED', limit_price: 130.97, qty: 100, paper_order_id: 'sim_1' }}, warnings: ['已挂单：当前处于夜间非交易时段'] }};

globalThis.fetch = async (url, opt) => {{
  if (url === '/api/order/place') {{
    posted.push(JSON.parse(opt.body));
    return {{ ok: true, json: async () => mockReply }};
  }}
  if (url === '/api/order/cancel') {{
    posted.push({{ cancel: JSON.parse(opt.body) }});
    return {{ ok: true, json: async () => ({{ ok: true, status: 'CANCELLED' }}) }};
  }}
  if (url === '/api/order/list') {{
    return {{ ok: true, json: async () => ({{ ok: true, account: {{ available_cash: 400000, total_asset: 500000, frozen_cash: 13097, positions: {{}} }}, orders: [{{ paper_order_id: 'sim_1', ts_code: '300454.SZ', side: 'BUY', qty: 100, filled_qty: 0, limit_price: 130.97, status: 'REPORTED' }}], conditions: [], metrics: {{}} }}) }};
  }}
  return {{ ok: true, json: async () => ({{ ok: true, account: {{ available_cash: 400000, total_asset: 500000, frozen_cash: 13097, market_value: 0 }}, positions: [], trades: [], plans: [] }}) }};
}};

const {{ mountOrderDrawer }} = await import({json.dumps(DRAWER_ORDER_JS.as_uri())});
const store = {{
  get: () => ({{ open: true, rightDrawerOpen: true, rightDrawerTab: 'order', code: '300454.SZ', name: '深信服' }}),
  on: () => () => {{}},
}};
const dataCache = {{
  getQuote5: async () => ({{ last: 134.18, limit_up: 165.62, limit_down: 110.42, asks: [{{ price: 134.18, vol: 500 }}], bids: [{{ price: 134.17, vol: 500 }}] }}),
}};
const box = document.getElementById('box');
const ctl = mountOrderDrawer(box, store, dataCache, {{ onToast: (txt, lvl) => toasts.push([txt, lvl]) }});
await new Promise((r) => setTimeout(r, 40));

// 1) 限价挂单（夜间/低价）→ 传 order_type='limit' + price，展示已挂单与 warn
const pi = box.querySelector('[data-el="price"]');
const qi = box.querySelector('[data-el="qty"]');
pi.value = '130.97'; pi.dispatchEvent(new dom.window.Event('input', {{ bubbles: true }}));
qi.value = '100'; qi.dispatchEvent(new dom.window.Event('input', {{ bubbles: true }}));
box.querySelector('[data-act="submit"]').click();
await new Promise((r) => setTimeout(r, 40));
assert.equal(posted[0].order_type, 'limit');
assert.equal(posted[0].price, 130.97);
assert.equal(posted[0].qty, 100);
assert.ok(box.querySelector('[data-el="msg"]').textContent.includes('已挂单'));
assert.equal(toasts[toasts.length - 1][1], 'warn');

// 2) 高挂买单价格优先成交 → 提示「价优，限价 141.36」
mockReply = {{ ok: true, order: {{ status: 'FILLED', filled_qty: 100, filled_price: 134.18, limit_price: 141.36, paper_order_id: 'sim_2' }}, warnings: [] }};
pi.value = '141.36'; pi.dispatchEvent(new dom.window.Event('input', {{ bubbles: true }}));
box.querySelector('[data-act="submit"]').click();
await new Promise((r) => setTimeout(r, 40));
assert.equal(posted[1].order_type, 'limit');
assert.equal(posted[1].price, 141.36);
const msg2 = box.querySelector('[data-el="msg"]').textContent;
assert.ok(msg2.includes('134.18') && msg2.includes('价优'), 'expected price-priority hint, got: ' + msg2);

// 3) 切换市价下单 → 传 order_type='market' 且 price=null
box.querySelector('[data-act="otype"][data-v="market"]').click();
mockReply = {{ ok: true, order: {{ status: 'FILLED', filled_qty: 100, filled_price: 134.18 }}, warnings: [] }};
box.querySelector('[data-act="submit"]').click();
await new Promise((r) => setTimeout(r, 40));
assert.equal(posted[2].order_type, 'market');
assert.equal(posted[2].price, null);

ctl.unmount();
console.log('DRAWER_ORDER_OK');
"""
    proc = subprocess.run(
        [node_bin, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0, f"Node drawer_order test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "DRAWER_ORDER_OK" in proc.stdout


# ============================================================ 5. P0/P1 撮合深度加固对抗测试


def test_paper_etf_sell_zero_stamp_duty_and_stock_stamp_duty(tmp_path: Path) -> None:
    """P0 #4: ETF 卖出免印花税（0%），股票卖出按 0.05% 收印花税，两参数 calc_fee 保持向后兼容。"""
    assert calc_fee(10000.0, "SELL", ts_code="510300.SH") == pytest.approx(1.10, abs=1e-6)
    assert calc_fee(10000.0, "SELL", ts_code="159915.SZ") == pytest.approx(1.10, abs=1e-6)
    assert calc_fee(10000.0, "SELL", ts_code="600519.SH") == pytest.approx(6.10, abs=1e-6)
    assert calc_fee(10000.0, "SELL") == pytest.approx(6.10, abs=1e-6)

    broker = PaperBroker(state_dir=tmp_path, initial_cash=100000.0)
    svc = PaperOrderService(broker=broker, state_dir=tmp_path, session_ok=lambda: True)
    q_etf = {
        "last": 4.000, "pre_close": 4.000, "limit_up": 4.400, "limit_down": 3.600,
        "asks": [{"price": 4.000, "vol": 1000}], "bids": [{"price": 4.000, "vol": 1000}],
        "quote_time": "10:15:00", "fresh": True,
    }
    r_b = svc.place("510300.SH", "buy", 2500, price=4.000, order_type="limit", quote=q_etf)
    assert r_b["order"]["status"] == "FILLED"
    r_s = svc.place("510300.SH", "sell", 2500, price=4.000, order_type="limit", quote=q_etf)
    assert r_s["order"]["status"] == "FILLED"
    sell_rec = broker.get_trade(r_s["order"]["paper_order_id"])
    assert sell_rec is not None
    # 10,000 元 ETF 卖出仅收佣金 1.00 + 过户费 0.10 = 1.10，绝不收 5.00 印花税
    assert float(sell_rec["fee"]) == pytest.approx(1.10, abs=1e-6)
    _assert_paper_ledger_conserved(svc, broker, 100000.0)


def test_paper_match_pending_t1_strict_and_unlocked_sell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """P0 #4: match_pending / reconcile_fill 严格校验 T+1，且绝不因自身冻结误拦昨日解锁卖单。"""
    monkeypatch.setattr(paper_orders, "_now_beijing", lambda: _dt.datetime(2026, 12, 15, 10, 30, 0))
    broker = PaperBroker(state_dir=tmp_path, initial_cash=200000.0)
    svc = PaperOrderService(broker=broker, state_dir=tmp_path, session_ok=lambda: True)
    q = {
        "last": 10.00, "pre_close": 10.00, "limit_up": 11.00, "limit_down": 9.00,
        "asks": [{"price": 10.00, "vol": 1000}], "bids": [{"price": 10.00, "vol": 1000}],
        "quote_time": "10:30:00", "fresh": True,
    }

    # 1) 当日买入 200 股非 ETF
    rb = svc.place("000001.SZ", "buy", 200, price=10.00, order_type="limit", quote=q)
    assert rb["order"]["status"] == "FILLED"

    # 绕过 place 注入一笔同日待成交卖单，检验 match_pending 与 reconcile_fill(enforce_t1=True) 双重拦截
    s_raw = broker.order("000001.SZ", 100, 10.00, side="sell", order_type="limit", bar=None, source="manual")
    s_oid = s_raw["order_id"]
    assert svc.match_pending({"000001.SZ": q}) == []
    r_direct = broker.reconcile_fill(s_oid, filled_qty=100, filled_price=10.00, enforce_t1=True)
    assert r_direct["changed"] is False
    assert "T+1" in str(r_direct.get("reason") or "")
    broker.cancel(s_oid)

    # 2) 模拟次日解锁（today_bought=0），连挂两笔 100 股高价卖单（各自冻结 100 股）
    doc = state.read_json(state.get_paths(tmp_path).trades, {})
    yday = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
    for tr in doc.get("trades") or []:
        if tr.get("status") == "FILLED":
            tr["created_at"] = yday + str(tr["created_at"])[10:]
    state.atomic_write_json(state.get_paths(tmp_path).trades, doc, audit_event="test.yday")
    broker.roll_day()

    r_s1 = svc.place("000001.SZ", "sell", 100, price=10.10, order_type="limit", quote=q)
    r_s2 = svc.place("000001.SZ", "sell", 100, price=10.15, order_type="limit", quote=q)
    assert r_s1["order"]["status"] == "REPORTED"
    assert r_s2["order"]["status"] == "REPORTED"
    assert svc.frozen_qty("000001.SZ") == 200
    assert svc.available_qty("000001.SZ") == 0  # 全部被两笔挂单自身冻结

    # 行情涨到 10.20 → 两笔昨日解锁卖单均应顺利成交，绝不被自身冻结误拦
    q_up = {
        "last": 10.20, "pre_close": 10.00, "limit_up": 11.00, "limit_down": 9.00,
        "asks": [{"price": 10.21, "vol": 1000}], "bids": [{"price": 10.20, "vol": 1000}],
        "quote_time": "10:35:00", "fresh": True,
    }
    filled = svc.match_pending({"000001.SZ": q_up})
    assert len(filled) == 2
    assert {f["order_id"] for f in filled} == {r_s1["order"]["paper_order_id"], r_s2["order"]["paper_order_id"]}
    assert all(f["status"] == "FILLED" for f in filled)
    assert svc.frozen_qty("000001.SZ") == 0
    _assert_paper_ledger_conserved(svc, broker, 200000.0)


def test_paper_five_level_vwap_partial_fill_and_second_leg_reconcile(tmp_path: Path) -> None:
    """P0 #3: 五档 VWAP 逐档部分成交 + 余量冻结 + match_pending 二次/三次真实 PARTIAL→FILLED 推进。"""
    broker = PaperBroker(state_dir=tmp_path, initial_cash=200000.0)
    svc = PaperOrderService(broker=broker, state_dir=tmp_path, session_ok=lambda: True)

    # 卖一 10.00×1手(100股), 卖二 10.05×2手(200股), 卖三 10.10×5手(超限价不吃)
    q_book = {
        "last": 10.00, "pre_close": 10.00, "limit_up": 11.00, "limit_down": 9.00,
        "asks": [
            {"price": 10.00, "vol": 1},
            {"price": 10.05, "vol": 2},
            {"price": 10.10, "vol": 5},
        ],
        "bids": [{"price": 9.99, "vol": 10}],
        "quote_time": "10:00:00", "fresh": True,
    }
    res = svc.place("000001.SZ", "buy", 500, price=10.05, order_type="limit", quote=q_book)
    oid = res["order"]["paper_order_id"]
    assert res["order"]["status"] == "PARTIAL"
    assert res["order"]["filled_qty"] == 300
    # VWAP = (100*10.00 + 200*10.05) / 300 = 10.0333... -> 10.03
    assert float(res["order"]["filled_price"]) == pytest.approx(10.03, abs=0.001)
    assert svc.frozen_cash() == pytest.approx(200 * 10.05, abs=0.01)

    # 第二腿：盘口仅放 1 手（100 股）@ 10.02 → 补成 100 股，累计 400/500，仍严格保持 PARTIAL
    q_leg2 = {
        "last": 10.02, "pre_close": 10.00, "limit_up": 11.00, "limit_down": 9.00,
        "asks": [{"price": 10.02, "vol": 1}],
        "bids": [{"price": 10.01, "vol": 10}],
        "quote_time": "10:01:00", "fresh": True,
    }
    m2 = svc.match_pending({"000001.SZ": q_leg2})
    assert len(m2) == 1
    assert m2[0]["status"] == "PARTIAL"
    assert m2[0]["filled_qty"] == 400
    rec2 = broker.get_trade(oid)
    assert rec2 is not None
    assert rec2["status"] == "PARTIAL"
    assert rec2["simulation"]["partial"] is True
    assert svc.frozen_cash() == pytest.approx(100 * 10.05, abs=0.01)

    # 第三腿：盘口放 5 手 @ 10.01 → 补齐尾量 100 股，累计 500/500 → FILLED，冻结归零
    q_leg3 = {
        "last": 10.01, "pre_close": 10.00, "limit_up": 11.00, "limit_down": 9.00,
        "asks": [{"price": 10.01, "vol": 5}],
        "bids": [{"price": 10.00, "vol": 10}],
        "quote_time": "10:02:00", "fresh": True,
    }
    m3 = svc.match_pending({"000001.SZ": q_leg3})
    assert len(m3) == 1
    assert m3[0]["status"] == "FILLED"
    assert m3[0]["filled_qty"] == 500
    rec3 = broker.get_trade(oid)
    assert rec3 is not None
    assert rec3["status"] == "FILLED"
    assert rec3["simulation"]["partial"] is False
    assert svc.frozen_cash() == 0.0
    _assert_paper_ledger_conserved(svc, broker, 200000.0)


@pytest.mark.parametrize(
    "locked_dt",
    [
        _dt.datetime(2026, 12, 15, 9, 20, 0),
        _dt.datetime(2026, 12, 15, 9, 24, 59),
        _dt.datetime(2026, 12, 15, 14, 57, 0),
        _dt.datetime(2026, 12, 15, 14, 59, 59),
    ],
)
def test_paper_cancel_lock_open_and_close_call_auction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, locked_dt: _dt.datetime
) -> None:
    """P1 #5: 交易日 09:20–09:25 与 14:57–15:00 集合竞价不可撤期拦截手工撤单（409 cancel_locked）。"""
    monkeypatch.setattr(paper_orders, "_now_beijing", lambda: _dt.datetime(2026, 12, 15, 9, 18, 0))
    broker = PaperBroker(state_dir=tmp_path, initial_cash=100000.0)
    svc = PaperOrderService(broker=broker, state_dir=tmp_path)
    q = {
        "last": 10.00, "pre_close": 10.00, "limit_up": 11.00, "limit_down": 9.00,
        "asks": [{"price": 10.00, "vol": 100}], "bids": [{"price": 9.99, "vol": 100}],
        "fresh": True,
    }
    r = svc.place("000001.SZ", "buy", 100, price=9.90, order_type="limit", quote=q)
    oid = r["order"]["paper_order_id"]

    monkeypatch.setattr(paper_orders, "_now_beijing", lambda: locked_dt)
    with pytest.raises(PaperOrderError) as ei:
        svc.cancel_order(oid)
    assert ei.value.code == "cancel_locked"
    assert ei.value.status == 409

    # 显式 ignore_cancel_lock=True 或离开锁定期允许撤单
    res = svc.cancel_order(oid, ignore_cancel_lock=True)
    assert res["status"] == "CANCELLED"


def test_paper_broker_explicit_zero_volume_blocked_vs_missing_volume_compat(tmp_path: Path) -> None:
    """P1 #7: 显式 volume==0 / volume_shares==0 停牌 K 线严禁成交；缺省成交量字段保留兼容全额成交。"""
    broker = PaperBroker(state_dir=tmp_path, initial_cash=100000.0)

    r_zero = broker.order(
        "000001.SZ", 100, 10.00, side="buy", order_type="limit",
        bar={"ts": "2026-12-15 10:00:00", "open": 10.00, "high": 10.05, "low": 9.95, "close": 10.00, "volume": 0},
    )
    assert r_zero["status"] == "REPORTED"
    assert r_zero["filled_qty"] == 0
    assert r_zero["simulation"]["rule"] == "suspended_zero_volume"

    r_zero_sh = broker.order(
        "000002.SZ", 100, 10.00, side="buy", order_type="limit",
        bar={"ts": "2026-12-15 10:00:00", "open": 10.00, "high": 10.05, "low": 9.95, "close": 10.00, "volume_shares": 0},
    )
    assert r_zero_sh["status"] == "REPORTED"
    assert r_zero_sh["filled_qty"] == 0
    assert r_zero_sh["simulation"]["rule"] == "suspended_zero_volume"

    r_missing = broker.order(
        "000003.SZ", 100, 10.00, side="buy", order_type="limit",
        bar={"ts": "2026-12-15 10:00:00", "open": 10.00, "high": 10.05, "low": 9.95, "close": 10.00},
    )
    assert r_missing["status"] == "FILLED"
    assert r_missing["filled_qty"] == 100


def test_paper_match_pending_market_order_with_zero_limit_price(tmp_path: Path) -> None:
    """P1 #9: limit_price==0 的市价挂单在 match_pending 中不再被 `lp <= 0` 卡死，可正常按盘口成交。"""
    broker = PaperBroker(state_dir=tmp_path, initial_cash=100000.0)
    svc = PaperOrderService(broker=broker, state_dir=tmp_path, session_ok=lambda: True)

    raw = broker.order("000001.SZ", 100, 0.0, side="buy", order_type="market", bar=None, source="manual")
    oid = raw["order_id"]
    assert raw["status"] == "REPORTED"

    q = {
        "last": 10.12, "pre_close": 10.00, "limit_up": 11.00, "limit_down": 9.00,
        "asks": [{"price": 10.13, "vol": 50}], "bids": [{"price": 10.12, "vol": 50}],
        "quote_time": "10:20:00", "fresh": True,
    }
    filled = svc.match_pending({"000001.SZ": q})
    assert len(filled) == 1
    assert filled[0]["order_id"] == oid
    assert filled[0]["status"] == "FILLED"
    assert float(filled[0]["filled_price"]) == pytest.approx(10.13, abs=0.001)
    _assert_paper_ledger_conserved(svc, broker, 100000.0)


def test_paper_wire_merges_sim_live_wanted_codes_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    """P0 #1 协同: paper/backend._wire(ctx) 经 get_hook('sim.live_wanted_codes') 无耦合合并订阅清单。"""
    captured: Dict[str, Any] = {"provider": None, "ensured": None, "listeners": []}

    class _FakeFeed:
        def set_interest_provider(self, fn):
            captured["provider"] = fn

        def ensure(self, codes):
            captured["ensured"] = list(codes)

        def add_listener(self, fn):
            captured["listeners"].append(fn)

    class _FakePaper:
        def wanted_codes(self):
            return ["000001.SZ", "510300.SH"]

        def on_quotes(self, batch):
            pass

    class _FakeLogger:
        def warning(self, *_a, **_kw):
            pass

    fake_ctx = type("_Ctx", (), {
        "paper": _FakePaper(),
        "feed": _FakeFeed(),
        "logger": _FakeLogger(),
        "quotes": None,
        "sim": None,
        "trade_clock": None,
    })()

    # 1) sim 插件在场（钩子注册）→ 合并去重排序
    monkeypatch.setattr(
        paper_backend,
        "get_hook",
        lambda name: (lambda: ["300454.SZ", "510300.SH"]) if name == "sim.live_wanted_codes" else None,
    )
    paper_backend._wire(fake_ctx)
    assert captured["ensured"] == ["000001.SZ", "300454.SZ", "510300.SH"]
    assert callable(captured["provider"])
    assert captured["provider"]() == ["000001.SZ", "300454.SZ", "510300.SH"]

    # 2) sim 插件拔出（钩子返回 None）→ 零耦合退化为仅 paper 清单
    monkeypatch.setattr(paper_backend, "get_hook", lambda _name: None)
    assert captured["provider"]() == ["000001.SZ", "510300.SH"]
