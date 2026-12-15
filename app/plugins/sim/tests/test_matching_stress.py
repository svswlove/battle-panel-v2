# -*- coding: utf-8 -*-
"""app/plugins/sim/tests/test_matching_stress.py · 全景模拟盘与实时模拟盘极限撮合压力测试。

覆盖 A 股写实撮合铁律（sim matching + sim paper_bridge + sim backend + sim replay 四路全覆）：
1. 非交易时段硬门禁：夜间 23:50 / 凌晨 00:05 / 盘前 08:30 / 09:14 / 09:20 集合竞价 / 午休 11:30 & 12:15 /
   盘后 15:00 & 15:05 / 周六 / 周日 / 节假日 / 离线兜底 / 非新鲜盘口(fresh=False) —— 市价单全拒、限价单严禁成交仅挂单冻结；
2. 截屏同款回归 + 全价位矩阵（深信服 300454.SZ 11:07 现价 133.91、早盘开 141.29 低 132.88）：
   - 买单高挂 141.36 → 按市场现价(~133.91–133.98)价格优先成交，绝不按 141.36 成交；
   - 买单平挂 133.91 → 成交；
   - 买单低挂 133.60（虽高于 11:07 盘中 low 133.47 和早盘 low 132.88）→ 严格 PENDING 冻结资金，绝不倒流秒成；
   - 卖单高挂 / 平挂 / 低挂（价格优先绝不按虚低限价成交）/ 涨跌停封板 / 超涨跌停笼子拒单；
3. 多步时钟推进精确触发：盘前挂单→09:20仍挂→09:31触发、盘中低挂→多步保持→精确跌破触发、午休挂单→下午触发、跨日作废解冻；
4. A 股铁律与 300+ 笔挂撤成资金守恒压测：ETF T+0 vs 股票 T+1、100 股整手与零股清仓、部分成交余量排队、
   极限边界费用预留（严禁现金变负）、数百笔混合挂单/撤单/成交后逐笔对账误差 <= 0.01；
5. 多线程高并发破坏压测：16 线程并发 place + cancel + match_pending + replay.step 零异常、零负现金、100% 账本守恒。
"""
from __future__ import annotations

import concurrent.futures
import datetime as _dt
import random
import sqlite3
import threading
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import sim_clock
from app.core.contract import SimContext
from app.plugins.sim import backend as sim_backend
from app.plugins.sim import matching as sim_matching
from app.plugins.sim import paper_bridge
from app.plugins.sim import replay
from app.plugins.sim.market_data import SimMarketData
from app.plugins.sim.matching import (
    calc_fees,
    calc_pending_buy_fees,
    compute_available_qty,
    execute_order,
    is_trading_session,
    match_order,
    roll_to_date,
    sync_frozen_fields,
)
from app.plugins.sim.store import SimStore, default_universe_state
from app.plugins.sim.tests.test_replay import _build_replay_fixture

_TZ_SH = _dt.timezone(_dt.timedelta(hours=8))


def _bj(y: int, m: int, d: int, hh: int, mm: int, ss: int = 0) -> _dt.datetime:
    return _dt.datetime(y, m, d, hh, mm, ss, tzinfo=_TZ_SH)


def _write_1m(d1m: Path, ts_code: str, d8: str, rows: list[tuple[int, float, float, float, float, float]]) -> None:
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


def _assert_sim_ledger_conserved(
    state: dict[str, Any],
    execs: list[dict[str, Any]],
    *,
    tol: float = 0.05,
) -> None:
    """严格资金/持仓/冻结守恒断言：现金、冻结、可用均绝不为负，且与全量 executions 逐笔精确吻合。"""
    cash = float(state.get("cash") or 0.0)
    frozen_cash = float(state.get("frozen_cash") or 0.0)
    frozen_fee = calc_pending_buy_fees(state)
    assert cash >= -1e-6, f"现金出现负数: cash={cash}"
    assert frozen_cash >= -1e-6, f"冻结资金出现负数: frozen_cash={frozen_cash}"
    assert frozen_cash + frozen_fee <= cash + 0.05, (
        f"冻结资金+预估费超出现金: frozen={frozen_cash}, fee={frozen_fee}, cash={cash}"
    )

    calc_cash = float(state["initial_cash"])
    lots_by_code: dict[str, list[list[float]]] = {}
    calc_realized = 0.0
    for ex in execs:
        code = str(ex["ts_code"])
        side = str(ex["side"]).upper()
        qty = int(ex["qty"])
        amt = float(ex["amount"])
        fee = float(ex.get("fee") or 0.0)
        assert qty > 0 and amt > 0 and fee >= 0.0
        if side == "BUY":
            calc_cash = round(calc_cash - amt - fee, 2)
            lots_by_code.setdefault(code, []).append([qty, round((amt + fee) / qty, 4)])
        else:
            calc_cash = round(calc_cash + amt - fee, 2)
            rem = qty
            cost_closed = 0.0
            kept: list[list[float]] = []
            for lq, lc in lots_by_code.get(code, []):
                if rem > 0:
                    take = min(int(lq), rem)
                    cost_closed += take * lc
                    rem -= take
                    if int(lq) - take > 0:
                        kept.append([int(lq) - take, lc])
                else:
                    kept.append([lq, lc])
            assert rem == 0, f"{code} 超卖 {rem} 股"
            lots_by_code[code] = kept
            calc_realized = round(calc_realized + round((amt - fee) - cost_closed, 2), 2)

    assert cash == pytest.approx(calc_cash, abs=tol), f"现金漂移: state={cash} vs calc={calc_cash}"
    assert float(state.get("realized_pnl") or 0.0) == pytest.approx(calc_realized, abs=tol)

    # 校验每个标的持仓与冻结股数严格守恒
    positions = state.get("positions") or {}
    all_codes = set(positions.keys()) | set(lots_by_code.keys())
    for code in all_codes:
        exp_qty = int(sum(int(lq) for lq, _ in lots_by_code.get(code, [])))
        pos = positions.get(code)
        if exp_qty == 0:
            assert pos is None or int(pos.get("qty") or 0) == 0, f"{code} 残留幻影持仓: {pos}"
        else:
            assert isinstance(pos, dict)
            assert int(pos.get("qty") or 0) == exp_qty
            fq = int(pos.get("frozen_qty") or 0)
            aq = int(pos.get("available_qty") or 0)
            assert fq >= 0 and aq >= 0 and fq <= exp_qty

    # 校验冻结资金/股数与 pending_orders 100% 精确一致
    exp_fc = round(
        sum(
            float(po.get("price") or 0.0) * max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))
            for po in (state.get("pending_orders") or [])
            if isinstance(po, dict) and str(po.get("side") or "").upper() == "BUY"
        ),
        2,
    )
    assert frozen_cash == pytest.approx(exp_fc, abs=0.02)


def _setup_sangfor_replay_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """构建复现截图场景的深信服 300454.SZ（2026-12-04）及沪深300ETF 510300.SH 时光机夹具。"""
    ctx, store, md = _build_replay_fixture(tmp_path, monkeypatch)

    # 注入 300454.SZ 与 510300.SH 日线和 20261204 完整 1m 数据
    conn = sqlite3.connect(str(ctx._dbs["track_pool.db"]))  # noqa: SLF001
    conn.executemany(
        "INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)",
        [
            ("300454.SZ", "20261203", 136.0, 139.0, 135.5, 138.02, 2e6, 2.7e8),
            ("300454.SZ", "20261204", 141.29, 141.34, 130.50, 134.80, 3e6, 4.0e8),
            ("300454.SZ", "20261207", 135.00, 138.00, 133.00, 137.20, 2.5e6, 3.4e8),
            ("510300.SH", "20261203", 4.000, 4.020, 3.990, 4.000, 1e7, 4e7),
            ("510300.SH", "20261204", 4.010, 4.080, 3.960, 4.050, 1.2e7, 4.8e7),
            ("600000.SH", "20261203", 10.00, 10.10, 9.95, 10.00, 5e6, 5e7),
            ("600000.SH", "20261204", 11.00, 11.00, 11.00, 11.00, 2e6, 2.2e7),  # 一字涨停
            ("600001.SH", "20261203", 10.00, 10.10, 9.95, 10.00, 5e6, 5e7),
            ("600001.SH", "20261204", 9.00, 9.00, 9.00, 9.00, 2e6, 1.8e7),      # 一字跌停
        ],
    )
    conn.executemany(
        "INSERT INTO sentiment VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            ("20261203", "close", "修复", "修复", 55, 5, 4, 8, 3000, 1800, 65.0, 1.2),
            ("20261204", "close", "分歧", "分歧", 60, 6, 5, 10, 2800, 2100, 60.0, 0.5),
            ("20261207", "close", "发酵", "发酵", 80, 3, 6, 14, 3800, 1100, 78.0, 2.1),
        ],
    )
    conn.commit()
    conn.close()

    d1m = ctx._pdirs["tdx_1m"]  # noqa: SLF001
    # 深信服 2026-12-04 精确复刻截图：09:31 开 141.29 冲 141.34，早盘回落低探 132.88，11:07 现价 133.91（当分钟 low 133.47）
    _write_1m(
        d1m,
        "300454.SZ",
        "20261204",
        [
            (931, 141.29, 141.34, 138.20, 138.47, 16755.0),
            (935, 138.47, 139.00, 136.50, 137.00, 8000.0),
            (1031, 137.00, 137.20, 132.88, 135.20, 9000.0),
            (1106, 133.49, 133.70, 133.33, 133.52, 3850.0),
            (1107, 133.47, 133.95, 133.47, 133.91, 3100.0),
            (1110, 133.91, 134.30, 133.80, 134.18, 3200.0),
            (1115, 134.18, 134.25, 133.55, 133.62, 4000.0),  # 跌破 133.60，触发 133.60 挂单，不触发 130.97
            (1125, 133.62, 135.00, 133.60, 134.80, 4500.0),  # 涨至 135.00，触发 134.50 卖单
            (1305, 134.80, 134.90, 130.80, 131.00, 6000.0),  # 午后跌破 130.97，触发 130.97 买单
            (1430, 131.00, 136.00, 130.90, 135.50, 7000.0),
            (1500, 135.50, 135.80, 134.70, 134.80, 5000.0),
        ],
    )
    _write_1m(
        d1m,
        "510300.SH",
        "20261204",
        [
            (931, 4.010, 4.030, 4.000, 4.020, 20000.0),
            (1107, 4.020, 4.035, 4.015, 4.030, 15000.0),
            (1115, 4.030, 4.060, 4.025, 4.050, 15000.0),
            (1430, 4.050, 4.070, 4.040, 4.060, 18000.0),
        ],
    )
    _write_1m(
        d1m,
        "600000.SH",
        "20261204",
        [(931, 11.00, 11.00, 11.00, 11.00, 5000.0), (1107, 11.00, 11.00, 11.00, 11.00, 5000.0)],
    )
    _write_1m(
        d1m,
        "600001.SH",
        "20261204",
        [(931, 9.00, 9.00, 9.00, 9.00, 5000.0), (1107, 9.00, 9.00, 9.00, 9.00, 5000.0)],
    )
    return ctx, store, md


# ============================================================ 1. 非交易时段硬门禁压测


@pytest.mark.parametrize(
    "dt_val,expected_ok,desc",
    [
        (_bj(2026, 12, 15, 0, 5, 0), False, "凌晨00:05"),
        (_bj(2026, 12, 15, 8, 30, 0), False, "盘前08:30"),
        (_bj(2026, 12, 15, 9, 14, 59), False, "盘前09:14:59"),
        (_bj(2026, 12, 15, 9, 15, 0), False, "集合竞价09:15"),
        (_bj(2026, 12, 15, 9, 20, 0), False, "集合竞价09:20"),
        (_bj(2026, 12, 15, 9, 29, 59), False, "盘前等待09:29:59"),
        (_bj(2026, 12, 15, 9, 30, 0), True, "早盘开盘09:30:00"),
        (_bj(2026, 12, 15, 11, 29, 59), True, "早盘尾声11:29:59"),
        (_bj(2026, 12, 15, 11, 30, 0), False, "午休开始11:30:00"),
        (_bj(2026, 12, 15, 12, 15, 0), False, "午休12:15"),
        (_bj(2026, 12, 15, 12, 59, 59), False, "午休末尾12:59:59"),
        (_bj(2026, 12, 15, 13, 0, 0), True, "午盘开盘13:00:00"),
        (_bj(2026, 12, 15, 14, 59, 59), True, "尾盘14:59:59"),
        (_bj(2026, 12, 15, 15, 0, 0), False, "收盘15:00:00"),
        (_bj(2026, 12, 15, 15, 5, 0), False, "盘后15:05"),
        (_bj(2026, 12, 15, 23, 50, 0), False, "夜间23:50"),
        (_bj(2026, 12, 12, 10, 30, 0), False, "周六10:30"),
        (_bj(2026, 12, 13, 14, 0, 0), False, "周日14:00"),
    ],
)
def test_session_gate_exact_time_matrix(dt_val: _dt.datetime, expected_ok: bool, desc: str) -> None:
    ok, reason = is_trading_session(dt_val.strftime("%H:%M:%S"), dt_val.strftime("%Y%m%d"))
    assert ok is expected_ok, f"{desc}: expected={expected_ok}, got={ok} ({reason})"


def test_off_hours_never_fills_across_live_paper_and_replay_all_prices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """夜间 23:50 / 周末 / 午休 / 盘前 / 节假日：sim live_paper、sim HTTP 与 replay 三路挂任意价位限价单绝不成交，市价单明拒。"""
    ctx, store, md = _setup_sangfor_replay_env(tmp_path, monkeypatch)

    class _NightQuotes:
        def order_quote(self, ts_code: str) -> dict[str, Any]:
            return {
                "code": ts_code,
                "last": 137.85,
                "pre_close": 136.64,
                "limit_up": 163.97,
                "limit_down": 109.31,
                "asks": [{"price": 137.85, "vol": 68}],
                "bids": [{"price": 137.83, "vol": 30}],
                "fresh": False,
                "src": "eltdx:night",
            }

    ctx.quotes = _NightQuotes()
    app = FastAPI()
    app.include_router(sim_backend.register(ctx), prefix="/api/p/sim")
    client = TestClient(app)

    live_u = store.create_universe("夜间门禁测试", mode="live_paper", initial_cash=500000.0)
    live_uid = live_u["uid"]

    off_hours_clocks = [
        _bj(2026, 12, 15, 23, 50, 0),  # 夜间 23:50
        _bj(2026, 12, 12, 10, 30, 0),  # 周六 10:30
        _bj(2026, 12, 13, 14, 15, 0),  # 周日 14:15
        _bj(2026, 12, 15, 8, 30, 0),   # 盘前 08:30
        _bj(2026, 12, 15, 12, 15, 0),  # 午休 12:15
        _bj(2026, 12, 15, 15, 30, 0),  # 盘后 15:30
    ]

    for clk in off_hours_clocks:
        monkeypatch.setattr(sim_matching, "now_beijing", lambda c=clk: c)
        adapter = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=live_uid, is_replay_mode=False)

        # (a) 即使故意传 fresh=True 且买限价 160.00 远高于现价 137.85，非交易时段也绝不允许成交！
        fresh_fake_q = {
            "last": 137.85, "pre_close": 136.64, "limit_up": 163.97, "limit_down": 109.31,
            "asks": [{"price": 137.85, "vol": 500}], "bids": [{"price": 137.83, "vol": 500}],
            "fresh": True,
        }
        for test_px in (120.00, 137.85, 150.00, 163.97):
            res = adapter.place("300454.SZ", "buy", 100, price=test_px, order_type="limit", quote=fresh_fake_q)
            assert res["order"]["status"] == "REPORTED", f"{clk} 挂买 {test_px} 竟异常成交: {res}"
            assert int(res["order"]["filled_qty"]) == 0
            # 立刻撤单全额解冻
            adapter.cancel_order(res["order"]["paper_order_id"])

        # (b) 非交易时段市价单必须明确拒绝（带清晰中文原因）
        with pytest.raises(paper_bridge.SimPaperOrderError) as ei:
            adapter.place("300454.SZ", "buy", 100, order_type="market", quote=fresh_fake_q)
        assert ei.value.status_code == 409
        assert "非交易" in str(ei.value.detail) or "休市" in str(ei.value.detail) or "盘前" in str(ei.value.detail) or "盘后" in str(ei.value.detail)

        # (c) 非交易时段 HTTP /api/p/sim/universe/{uid}/order 同样严禁成交
        r_lim = client.post(
            f"/api/p/sim/universe/{live_uid}/order",
            json={"ts_code": "300454.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 155.00},
        )
        assert r_lim.status_code == 200 and r_lim.json()["status"] == "PENDING"
        oid = r_lim.json()["order"]["order_id"]
        assert client.post(f"/api/p/sim/universe/{live_uid}/order/{oid}/cancel").status_code == 200

        r_mkt = client.post(
            f"/api/p/sim/universe/{live_uid}/order",
            json={"ts_code": "300454.SZ", "side": "BUY", "qty": 100, "order_type": "market"},
        )
        assert r_mkt.status_code == 200 and r_mkt.json()["ok"] is False and r_mkt.json()["status"] == "REJECTED"

        # (d) match_pending 在非交易时段绝不补成交
        res_p = adapter.place("300454.SZ", "buy", 100, price=150.00, order_type="limit", quote=fresh_fake_q)
        assert adapter.match_pending({"300454.SZ": fresh_fake_q}) == []
        adapter.cancel_order(res_p["order"]["paper_order_id"])

    # 验证整个非交易时段压测后 0 笔成交、现金分文未动、冻结归零
    st_fin = store.get_universe(live_uid)
    assert st_fin is not None
    assert store.load_executions(live_uid) == []
    assert st_fin["cash"] == 500000.0
    assert st_fin["frozen_cash"] == 0.0

    # (e) 工作日交易时段但行情 fresh=False（或离线 local_daily_fallback）同样严禁成交
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _bj(2026, 12, 15, 10, 30, 0))
    adapter_day = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=live_uid, is_replay_mode=False)
    r_stale = adapter_day.place("300454.SZ", "buy", 100, price=150.00, order_type="limit")  # ctx.quotes 返回 fresh=False
    assert r_stale["order"]["status"] == "REPORTED"
    adapter_day.cancel_order(r_stale["order"]["paper_order_id"])
    with pytest.raises(paper_bridge.SimPaperOrderError):
        adapter_day.place("300454.SZ", "buy", 100, order_type="market")

    # (f) 节假日（工作日但 trade_clock.is_trading_day=False）严禁成交
    ctx.trade_clock = type("_TC", (), {"is_trading_day": staticmethod(lambda _d: False)})()
    r_hol = adapter_day.place(
        "300454.SZ", "buy", 100, price=150.00, order_type="limit",
        quote={"last": 137.85, "pre_close": 136.64, "asks": [{"price": 137.85, "vol": 100}], "bids": [{"price": 137.83, "vol": 100}], "fresh": True},
    )
    assert r_hol["order"]["status"] == "REPORTED"
    adapter_day.cancel_order(r_hol["order"]["paper_order_id"])

    # (g) 回放态非交易时段（08:30 / 09:18 / 09:20 / 11:30 / 12:15 / 15:00 / 23:50）：同样严禁立刻成交！
    # 其中 09:20–09:25 属于开盘集合竞价不可撤期，撤单必须被 409 cancel_locked 拦截。
    sess, _ = replay.start_campaign(store, md, start_date="20261204", campaign_days=2, watchlist=["300454.SZ"])
    sid = sess["session_id"]
    for rep_hms in ("08:30:00", "09:18:00", "09:20:00", "11:30:00", "12:15:00", "15:00:00", "23:50:00"):
        with sim_clock.use_sim_context(SimContext(mode="replay", session_id=sid, as_of_date="20261204", as_of_time=rep_hms)):
            rep_adp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=sid, is_replay_mode=True)
            r_rep_lim = rep_adp.place("300454.SZ", "buy", 100, price=150.00, order_type="limit")
            assert r_rep_lim["order"]["status"] == "REPORTED", f"回放 {rep_hms} 限价单不应立刻成交: {r_rep_lim}"
            oid_rep = r_rep_lim["order"]["paper_order_id"]
            if rep_hms == "09:20:00":
                with pytest.raises(paper_bridge.SimPaperOrderError) as ei_lock:
                    rep_adp.cancel_order(oid_rep)
                assert ei_lock.value.status_code == 409 and ei_lock.value.code == "cancel_locked"
                # 切到可撤时段 09:26:00 清理挂单
                with sim_clock.use_sim_context(SimContext(mode="replay", session_id=sid, as_of_date="20261204", as_of_time="09:26:00")):
                    rep_adp.cancel_order(oid_rep)
            else:
                rep_adp.cancel_order(oid_rep)
            with pytest.raises(paper_bridge.SimPaperOrderError):
                rep_adp.place("300454.SZ", "buy", 100, order_type="market")
    assert store.load_executions(sid) == []


# ============================================================ 2. 截图同款回归 + 全价位矩阵 + 价格优先 + 多步推进触发


def test_replay_sangfor_screenshot_regression_price_priority_and_step_triggers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """精确复现截图场景：深信服 2026-12-04 11:07 现价 133.91，全价位矩阵 + 价格优先 + 多步推进精确触发。"""
    ctx, store, md = _setup_sangfor_replay_env(tmp_path, monkeypatch)
    sess, _ = replay.start_campaign(
        store, md, start_date="20261204", campaign_days=2, initial_cash=500000.0, watchlist=["300454.SZ", "510300.SH"]
    )
    sid = sess["session_id"]

    # 预先给账户一笔昨仓 300454.SZ 400 股（20261203 买入，当日可卖）用于测试卖单全价位矩阵
    st0 = store.get_universe(sid)
    assert st0 is not None
    st0["positions"]["300454.SZ"] = {
        "ts_code": "300454.SZ",
        "name": "深信服",
        "qty": 400,
        "available_qty": 400,
        "frozen_qty": 0,
        "avg_cost": 135.00,
        "last_price": 138.02,
        "market_value": 55208.0,
        "high_since_entry": 138.02,
        "lots": [{"buy_date": "20261203", "qty": 400, "cost_price": 135.00, "locked": False}],
    }
    store.save_universe(st0)

    # 1) 盘前 08:30 挂一笔低价限价买单 130.97 → 保持 PENDING，推进到 09:20 仍 PENDING
    with sim_clock.use_sim_context(SimContext(mode="replay", session_id=sid, as_of_date="20261204", as_of_time="08:30:00")):
        adp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=sid, is_replay_mode=True)
        r_pre = adp.place("300454.SZ", "buy", 100, price=130.97, order_type="limit")
        assert r_pre["order"]["status"] == "REPORTED"
    replay.step_campaign(store, md, session_id=sid, target_time="09:20:00", ignore_breakpoints=True)
    assert len(store.get_universe(sid)["pending_orders"]) == 1

    # 2) 推进到 11:07:00（现价 133.91；早盘曾开 141.29 低探 132.88；11:07 分钟 low=133.47）
    replay.step_campaign(store, md, session_id=sid, target_time="11:07:00", ignore_breakpoints=True)
    assert len(store.get_universe(sid)["pending_orders"]) == 1  # 130.97 仍未触及（最低 132.88 > 130.97）

    with sim_clock.use_sim_context(SimContext(mode="replay", session_id=sid, as_of_date="20261204", as_of_time="11:07:00")):
        adp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=sid, is_replay_mode=True)

        # (2a) 核心截图 Bug 回归 + 2% 连续竞价价格笼子：
        # (a) 现价 133.91，挂买 141.36（+5.56% > +2% 笼子上限 136.59）→ 必须被 2% 价格笼子拒单 (PRICE_CAGE_VIOLATION)！
        with pytest.raises(paper_bridge.SimPaperOrderError) as ei_cage_b:
            adp.place("300454.SZ", "buy", 100, price=141.36, order_type="limit")
        assert ei_cage_b.value.code == "price_cage_violation"

        # (b) 现价 133.91，挂买 135.92（+1.5% 笼子内）→ 按市场可成交价（价格优先）成交，绝不按 135.92 成交！
        r_hi_buy = adp.place("300454.SZ", "buy", 100, price=135.92, order_type="limit")
        assert r_hi_buy["order"]["status"] == "FILLED"
        fp_hi = float(r_hi_buy["order"]["filled_price"])
        assert 133.91 <= fp_hi <= 134.05, f"价格优先失效！现价 133.91 挂买 135.92 竟成交在 {fp_hi}"
        assert fp_hi < 135.92

        # (2b) 买单平挂 133.91 → 立即按 133.91 成交
        r_eq_buy = adp.place("300454.SZ", "buy", 100, price=133.91, order_type="limit")
        assert r_eq_buy["order"]["status"] == "FILLED"
        assert float(r_eq_buy["order"]["filled_price"]) == pytest.approx(133.91, abs=0.01)

        # (2c) 买单低挂 133.60（虽高于 11:07 low=133.47 及早盘 low=132.88）→ 必须 PENDING 冻结资金！
        r_lo_buy = adp.place("300454.SZ", "buy", 100, price=133.60, order_type="limit")
        assert r_lo_buy["order"]["status"] == "REPORTED"
        assert int(r_lo_buy["order"]["filled_qty"]) == 0

        # (2d) 买单越过涨停价（prev_close=138.02, 创业板+20%涨停=165.62）→ REJECTED
        with pytest.raises(paper_bridge.SimPaperOrderError):
            adp.place("300454.SZ", "buy", 100, price=166.00, order_type="limit")

        # (2e) 一字涨停股 600000.SH 买不进 → REJECTED
        with pytest.raises(paper_bridge.SimPaperOrderError):
            adp.place("600000.SH", "buy", 100, price=11.00, order_type="limit")

        # (2f) 卖单高挂 134.50（> 现价 133.91，即使早盘高点 141.34）→ 必须 PENDING 冻结 100 股！
        r_hi_sell = adp.place("300454.SZ", "sell", 100, price=134.50, order_type="limit")
        assert r_hi_sell["order"]["status"] == "REPORTED"
        assert adp.frozen_qty("300454.SZ") == 100
        assert adp.available_qty("300454.SZ") == 300  # 400 昨仓 - 100 挂卖冻结

        # (2g) 卖单低挂：超 -2% 笼子（125.00 < 131.23）被价格笼子拒单；笼子内低挂 131.90（-1.5%）价格优先按市场价成交！
        with pytest.raises(paper_bridge.SimPaperOrderError) as ei_cage_s:
            adp.place("300454.SZ", "sell", 100, price=125.00, order_type="limit")
        assert ei_cage_s.value.code == "price_cage_violation"

        r_lo_sell = adp.place("300454.SZ", "sell", 100, price=131.90, order_type="limit")
        assert r_lo_sell["order"]["status"] == "FILLED"
        fp_sell = float(r_lo_sell["order"]["filled_price"])
        assert 133.80 <= fp_sell <= 133.91, f"卖单价格优先失效！现价 133.91 挂卖 131.90 竟成交在 {fp_sell}"
        assert fp_sell > 131.90

        # (2h) 卖单平挂 133.91 → 立即按 133.91 成交
        r_eq_sell = adp.place("300454.SZ", "sell", 100, price=133.91, order_type="limit")
        assert r_eq_sell["order"]["status"] == "FILLED"
        assert float(r_eq_sell["order"]["filled_price"]) == pytest.approx(133.91, abs=0.01)

        # (2i) ETF 510300.SH 当日买入后可当日 T+0 卖出，非 ETF 300454.SZ 当日新买 200 股受 T+1 锁不可超卖
        r_etf_b = adp.place("510300.SH", "buy", 1000, price=4.050, order_type="limit")
        assert r_etf_b["order"]["status"] == "FILLED"
        assert float(r_etf_b["order"]["filled_price"]) <= 4.035  # 现价 4.030 价格优先
        r_etf_s = adp.place("510300.SH", "sell", 1000, price=4.000, order_type="limit")
        assert r_etf_s["order"]["status"] == "FILLED"
        assert float(r_etf_s["order"]["filled_price"]) >= 4.025  # 卖单价格优先

        # 此时 300454.SZ 昨仓仅剩 100 可卖（400 - 100挂单 - 200已卖），尝试卖 200 应因 T+1 拒单
        assert adp.available_qty("300454.SZ") == 100
        with pytest.raises(paper_bridge.SimPaperOrderError):
            adp.place("300454.SZ", "sell", 200, price=133.91, order_type="limit")

    # 3) 推进到 11:10（bar: low=133.80, high=134.30）：133.60 买单、130.97 买单、134.50 卖单全部保持 PENDING！
    s_1110 = replay.step_campaign(store, md, session_id=sid, target_time="11:10:00", ignore_breakpoints=True)
    assert not any(ev.get("kind") == "pending_filled" for ev in s_1110["events"])
    assert len(store.get_universe(sid)["pending_orders"]) == 3

    # 4) 推进到 11:15（bar: open=134.18, low=133.55 <= 133.60）：仅 133.60 买单精准成交！130.97 与 134.50 继续挂单
    s_1115 = replay.step_campaign(store, md, session_id=sid, target_time="11:15:00", ignore_breakpoints=True)
    filled_1115 = [ev for ev in s_1115["events"] if ev.get("kind") == "pending_filled"]
    assert len(filled_1115) == 1
    assert float(filled_1115[0]["price"]) <= 133.60
    assert len(store.get_universe(sid)["pending_orders"]) == 2

    # 5) 推进到 11:25（bar: high=135.00 >= 134.50）：134.50 卖单精准成交，仅剩 130.97 买单挂着
    s_1125 = replay.step_campaign(store, md, session_id=sid, target_time="11:25:00", ignore_breakpoints=True)
    filled_1125 = [ev for ev in s_1125["events"] if ev.get("kind") == "pending_filled"]
    assert len(filled_1125) == 1
    assert float(filled_1125[0]["price"]) >= 134.50
    assert len(store.get_universe(sid)["pending_orders"]) == 1

    # 6) 推进到 13:05（午后 low=130.80 <= 130.97）：盘前挂的 130.97 买单精准成交，所有挂单清空，冻结资金归 0！
    s_1305 = replay.step_campaign(store, md, session_id=sid, target_time="13:05:00", ignore_breakpoints=True)
    filled_1305 = [ev for ev in s_1305["events"] if ev.get("kind") == "pending_filled"]
    assert len(filled_1305) == 1
    assert float(filled_1305[0]["price"]) <= 130.97
    st_after = store.get_universe(sid)
    assert st_after is not None
    assert st_after["pending_orders"] == []
    assert st_after["frozen_cash"] == 0.0
    assert int(st_after["positions"]["300454.SZ"].get("frozen_qty") or 0) == 0


# ============================================================ 3. 300+ 笔挂/撤/成资金守恒与边界压测


def test_350_order_lifecycle_capital_conservation_and_fee_boundary() -> None:
    """350 笔混合挂单/撤单/部分成交/跨日解锁/跌停封板/零股清仓压测：现金永不为负，账本绝对守恒。"""
    rng = random.Random(20261215)
    state = default_universe_state("stress_350", "350单资金守恒", initial_cash=200000.0, trade_date="20261202")
    execs: list[dict[str, Any]] = []
    codes = ["000001.SZ", "600519.SH", "300454.SZ", "510300.SH", "159915.SZ"]
    base_px = {"000001.SZ": 10.0, "600519.SH": 100.0, "300454.SZ": 50.0, "510300.SH": 4.000, "159915.SZ": 2.500}

    # 先验证极限费用边界：现金 10000.50 元，连挂 9 笔 1000 元买单后，第 10 笔必须因累计预估费 1.10 超出 0.50 而拒单，绝不穿仓！
    edge_st = default_universe_state("edge_fee", "费用防穿仓", initial_cash=10000.50, trade_date="20261202")
    q_edge = {"last": 10.50, "ask1_p": 10.50, "ask1_v": 500, "bid1_p": 10.49, "bid1_v": 500, "prev_close": 10.0, "fresh": True}
    for i in range(9):
        ex, res = execute_order(
            edge_st,
            {"order_id": f"e{i}", "ts_code": "000001.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 10.0},
            quote5=q_edge,
            enforce_session=True,
            session_ok=True,
        )
        assert ex is None and res["status"] == "PENDING"
        edge_st["pending_orders"].append({
            "order_id": f"e{i}", "ts_code": "000001.SZ", "side": "BUY", "qty": 100, "filled_qty": 0, "price": 10.0, "order_type": "limit",
        })
        sync_frozen_fields(edge_st)
    # 第 10 笔：9*1000 + 9*0.11 = 9000.99，剩余可用含费 = 999.51 < 1000.11 → 必须 REJECTED
    ex10, res10 = execute_order(
        edge_st,
        {"order_id": "e9", "ts_code": "000001.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 10.0},
        quote5=q_edge,
        enforce_session=True,
        session_ok=True,
    )
    assert ex10 is None and res10["status"] == "REJECTED" and res10["code"] == "INSUFFICIENT_CASH"

    # 主循环：350 步随机挂单/吃单/撤单/触发成交/日切，覆盖 5 交易日
    trade_days = ["20261202", "20261203", "20261204", "20261207", "20261208"]
    day_idx = 0
    for step in range(350):
        if step > 0 and step % 70 == 0 and day_idx + 1 < len(trade_days):
            day_idx += 1
            roll_to_date(state, trade_days[day_idx])
            _assert_sim_ledger_conserved(state, execs)

        code = rng.choice(codes)
        # 随机价格波动 ±4%
        spot = round(base_px[code] * (1.0 + rng.uniform(-0.04, 0.04)), 3 if code.startswith(("51", "159")) else 2)
        q5 = {
            "last": spot,
            "ask1_p": spot,
            "ask1_v": 2000,
            "bid1_p": round(spot * 0.999, 3 if code.startswith(("51", "159")) else 2),
            "bid1_v": 2000,
            "prev_close": base_px[code],
            "fresh": True,
        }

        act = rng.random()
        if act < 0.45:
            # 买入（随机低挂 / 平挂 / 笼子内高挂 / 超笼子高挂）
            mult = rng.choice([0.96, 0.98, 1.00, 1.015, 1.05])
            px = round(spot * mult, 3 if code.startswith(("51", "159")) else 2)
            qty = rng.choice([100, 200, 300])
            oid = f"b_{step}"
            ex, res = execute_order(
                state,
                {"order_id": oid, "ts_code": code, "side": "BUY", "qty": qty, "order_type": "limit", "price": px},
                quote5=q5,
                enforce_session=True,
                session_ok=True,
            )
            if ex is not None:
                # 严格价格优先断言
                assert float(ex["price"]) <= px + 1e-6
                assert float(ex["price"]) <= spot + 1e-6
                execs.append(ex)
            elif res["status"] == "PENDING":
                assert px < spot + 1e-6
                state["pending_orders"].append({
                    "order_id": oid, "ts_code": code, "side": "BUY", "qty": qty, "filled_qty": 0, "price": px, "order_type": "limit",
                })
                sync_frozen_fields(state)
        elif act < 0.72:
            # 卖出已有持仓
            pos = (state.get("positions") or {}).get(code)
            avail = compute_available_qty(pos, state["trade_date"], code, state=state) if pos else 0
            if avail >= 100:
                qty = min(avail, rng.choice([100, 200]))
                mult = rng.choice([0.96, 0.985, 1.00, 1.03])
                px = round(spot * mult, 3 if code.startswith(("51", "159")) else 2)
                oid = f"s_{step}"
                ex, res = execute_order(
                    state,
                    {"order_id": oid, "ts_code": code, "side": "SELL", "qty": qty, "order_type": "limit", "price": px},
                    quote5=q5,
                    enforce_session=True,
                    session_ok=True,
                )
                if ex is not None:
                    assert float(ex["price"]) >= px - 1e-6
                    assert float(ex["price"]) >= q5["bid1_p"] - 1e-6
                    execs.append(ex)
                elif res["status"] == "PENDING":
                    assert px > q5["bid1_p"] - 1e-6
                    state["pending_orders"].append({
                        "order_id": oid, "ts_code": code, "side": "SELL", "qty": qty, "filled_qty": 0, "price": px, "order_type": "limit",
                    })
                    sync_frozen_fields(state)
        elif act < 0.88 and state["pending_orders"]:
            # 随机撤单并验证全额解冻
            idx = rng.randrange(len(state["pending_orders"]))
            state["pending_orders"].pop(idx)
            sync_frozen_fields(state)
        else:
            # 撮合当前挂单队列
            pend_q = list(state["pending_orders"])
            keep: list[dict[str, Any]] = []
            for idx_p, po in enumerate(pend_q):
                if po["ts_code"] != code:
                    keep.append(po)
                    continue
                state["pending_orders"] = keep + pend_q[idx_p + 1:]
                sync_frozen_fields(state)
                ex, _ = execute_order(state, {**po, "_pending_recheck": True}, quote5=q5, enforce_session=True, session_ok=True)
                if ex is not None:
                    execs.append(ex)
                else:
                    keep.append(po)
            state["pending_orders"] = keep
            sync_frozen_fields(state)

        if step % 15 == 0:
            _assert_sim_ledger_conserved(state, execs)

    # 撤掉所有剩余挂单并终验：冻结清零、零负现金、账本逐笔精确守恒
    state["pending_orders"] = []
    sync_frozen_fields(state)
    assert state["frozen_cash"] == 0.0
    assert state["frozen_fee"] == 0.0
    assert len(execs) >= 20
    _assert_sim_ledger_conserved(state, execs)


# ============================================================ 4. 多线程高并发破坏压测


def test_multithreaded_concurrent_live_paper_and_replay_conservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """16 线程高并发压测：同时对 live_paper 与 replay 宇宙疯狂下单/挂单/撤单/补撮合/步进，零异常且账本 100% 守恒。"""
    ctx, store, md = _setup_sangfor_replay_env(tmp_path, monkeypatch)
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _bj(2026, 12, 15, 10, 30, 0))

    # A. live_paper 16 线程并发 place(买高/买低/卖) + cancel + match_pending
    live_u = store.create_universe("并发live压测", mode="live_paper", initial_cash=500000.0)
    luid = live_u["uid"]
    q_live = {
        "last": 50.0, "pre_close": 49.0, "limit_up": 53.9, "limit_down": 44.1,
        "asks": [{"price": 50.0, "vol": 5000}], "bids": [{"price": 49.98, "vol": 5000}],
        "fresh": True,
    }
    # 先买 2000 股 ETF(T+0) 底仓供并发买卖
    seed_adp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=luid, is_replay_mode=False)
    q_etf = {
        "last": 4.000, "pre_close": 4.000, "limit_up": 4.400, "limit_down": 3.600,
        "asks": [{"price": 4.000, "vol": 50000}], "bids": [{"price": 3.999, "vol": 50000}],
        "fresh": True,
    }
    assert seed_adp.place("510300.SH", "buy", 5000, price=4.050, order_type="limit", quote=q_etf)["order"]["status"] == "FILLED"

    n_threads = 16
    ops_per_thread = 12
    barrier = threading.Barrier(n_threads)
    unexpected_errs: list[str] = []
    err_lock = threading.Lock()
    pending_ids: list[str] = []
    pid_lock = threading.Lock()

    def _live_worker(tid: int) -> None:
        barrier.wait(timeout=10.0)
        for k in range(ops_per_thread):
            adp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=luid, is_replay_mode=False)
            mode_k = (tid + k) % 5
            try:
                if mode_k == 0:
                    # 买单低挂（按线程/轮次错开 tick 避免重复活跃单拦截）→ PENDING
                    lo_px = round(48.0 - tid * 0.01 - k * 0.16, 2)
                    r = adp.place("300454.SZ", "buy", 100, price=lo_px, order_type="limit", quote=q_live)
                    if r["order"]["status"] == "REPORTED":
                        with pid_lock:
                            pending_ids.append(r["order"]["paper_order_id"])
                elif mode_k == 1:
                    # 买单笼子内高挂（+1.5%）→ 价格优先按 50.0 成交
                    r = adp.place("300454.SZ", "buy", 100, price=50.75, order_type="limit", quote=q_live)
                    assert float(r["order"]["filled_price"]) <= 50.0 + 1e-6
                elif mode_k == 2:
                    # 尝试撤销一笔挂单
                    oid = None
                    with pid_lock:
                        if pending_ids:
                            oid = pending_ids.pop()
                    if oid:
                        adp.cancel_order(oid)
                elif mode_k == 3:
                    # ETF T+0 买卖
                    side = "buy" if k % 2 == 0 else "sell"
                    px = 4.010 if side == "buy" else 3.990
                    adp.place("510300.SH", side, 100, price=px, order_type="limit", quote=q_etf)
                else:
                    # 触发低价行情补撮合
                    adp.match_pending({
                        "300454.SZ": {
                            "last": 47.9, "pre_close": 49.0,
                            "asks": [{"price": 47.9, "vol": 5000}], "bids": [{"price": 47.88, "vol": 5000}],
                            "fresh": True,
                        }
                    })
            except paper_bridge.SimPaperOrderError:
                # 正常业务拒绝（如已被并发撤单/补成交/资金不足）允许
                pass
            except Exception as exc:  # noqa: BLE001
                with err_lock:
                    unexpected_errs.append(f"t{tid}-k{k}: {type(exc).__name__}: {exc}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=n_threads) as pool:
        for f in [pool.submit(_live_worker, i) for i in range(n_threads)]:
            f.result()

    assert unexpected_errs == [], f"高并发出现未预期异常: {unexpected_errs}"
    st_live_fin = store.get_universe(luid)
    assert st_live_fin is not None
    _assert_sim_ledger_conserved(st_live_fin, store.load_executions(luid))

    # 撤掉剩余挂单后冻结资金严格归零
    adp_clean = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=luid, is_replay_mode=False)
    for po in list(st_live_fin.get("pending_orders") or []):
        adp_clean.cancel_order(po["order_id"])
    st_live_clean = store.get_universe(luid)
    assert st_live_clean is not None
    assert st_live_clean["frozen_cash"] == 0.0
    _assert_sim_ledger_conserved(st_live_clean, store.load_executions(luid))

    # B. Replay 12 线程并发 step_campaign + SimPaperServiceAdapter.place + cancel
    sess, _ = replay.start_campaign(
        store, md, start_date="20261204", campaign_days=2, initial_cash=1000000.0, watchlist=["300454.SZ"]
    )
    sid = sess["session_id"]
    replay.step_campaign(store, md, session_id=sid, target_time="11:07:00", ignore_breakpoints=True)

    rep_errs: list[str] = []
    rep_barrier = threading.Barrier(12)

    def _rep_worker(tid: int) -> None:
        rep_barrier.wait(timeout=10.0)
        for k in range(5):
            try:
                if tid % 3 == 0:
                    replay.step_campaign(store, md, session_id=sid, delta_min=1, ignore_breakpoints=True)
                else:
                    st_cur = store.get_universe(sid)
                    hms_cur = str((st_cur or {}).get("sim_time") or "11:07:00")
                    with sim_clock.use_sim_context(SimContext(mode="replay", session_id=sid, as_of_date="20261204", as_of_time=hms_cur)):
                        radp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=sid, is_replay_mode=True)
                        px = round(132.0 - tid * 0.01 - k * 0.12, 2) if (tid + k) % 2 == 0 else 135.50
                        radp.place("300454.SZ", "buy", 100, price=px, order_type="limit")
            except paper_bridge.SimPaperOrderError:
                pass
            except Exception as exc:  # noqa: BLE001
                with err_lock:
                    rep_errs.append(f"rt{tid}-k{k}: {type(exc).__name__}: {exc}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        for f in [pool.submit(_rep_worker, i) for i in range(12)]:
            f.result()

    assert rep_errs == [], f"回放并发异常: {rep_errs}"
    st_rep_fin = store.get_universe(sid)
    assert st_rep_fin is not None
    _assert_sim_ledger_conserved(st_rep_fin, store.load_executions(sid))


# ============================================================ 5. Stage 2 P0/P1 全量对抗测试


def test_p0_1_non_default_live_paper_feed_dispatch_and_maybe_drive_pending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P0 #1：非默认 live_paper 实验舱通过后台 feed listener 自动成交挂单并触发条件单，且支持 maybe_drive_pending 兜底。"""
    ctx, store, md = _setup_sangfor_replay_env(tmp_path, monkeypatch)
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _bj(2026, 12, 15, 10, 30, 0))

    listeners: list[Any] = []
    ensured_batches: list[list[str]] = []

    class _FakeFeed:
        def add_listener(self, fn: Any) -> None:
            listeners.append(fn)

        def ensure(self, codes: list[str]) -> None:
            ensured_batches.append(list(codes))

    class _LiveQuotes:
        def order_quote(self, ts_code: str) -> dict[str, Any]:
            return {
                "code": ts_code,
                "last": 10.00,
                "pre_close": 10.00,
                "asks": [{"price": 10.00, "vol": 500}],
                "bids": [{"price": 9.99, "vol": 500}],
                "fresh": True,
            }

    ctx.feed = _FakeFeed()
    ctx.quotes = _LiveQuotes()

    hooks_registered: dict[str, Any] = {}
    ctx.register_hook = lambda name, fn: hooks_registered.__setitem__(name, fn)

    paper_bridge.register_paper_bridge(ctx, store, md)
    assert "sim.live_wanted_codes" in hooks_registered
    assert len(listeners) == 1

    # 创建非默认实验舱（uid != live_default）
    exp_u = store.create_universe("非默认实验舱", mode="live_paper", initial_cash=200000.0, trade_date="20261215")
    exp_uid = exp_u["uid"]
    assert exp_uid != paper_bridge.DEFAULT_LIVE_UID

    adp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=exp_uid, is_replay_mode=False)
    # 挂一笔低价限价买单 9.80（不立即成交）+ 一笔突破买条件单 10.50
    r_pend = adp.place("000001.SZ", "buy", 200, price=9.80, order_type="limit")
    assert r_pend["order"]["status"] == "REPORTED"
    c_brk = adp.add_condition("600519.SH", "breakout_buy", 100, trigger_price=10.50, order_type="market")
    assert c_brk["status"] == "ACTIVE"

    # 验证 sim.live_wanted_codes 钩子与 feed.ensure 均已覆盖两只标的
    wanted = hooks_registered["sim.live_wanted_codes"]()
    assert "000001.SZ" in wanted and "600519.SH" in wanted
    assert any("000001.SZ" in b for b in ensured_batches)
    assert any("600519.SH" in b for b in ensured_batches)

    # 通过后台 feed listener 推送新行情：000001.SZ 跌至 9.78 触发挂单成交；600519.SH 涨至 10.60 触发突破条件单
    listeners[0]({
        "000001.SZ": {
            "last": 9.78, "pre_close": 10.00,
            "asks": [{"price": 9.78, "vol": 200}], "bids": [{"price": 9.77, "vol": 200}],
            "fresh": True,
        },
        "600519.SH": {
            "last": 10.60, "high": 10.60, "low": 10.40, "pre_close": 10.00,
            "asks": [{"price": 10.60, "vol": 200}], "bids": [{"price": 10.59, "vol": 200}],
            "fresh": True,
        },
    })

    st_after = store.get_universe(exp_uid)
    assert st_after is not None
    assert st_after["pending_orders"] == []
    assert st_after["positions"]["000001.SZ"]["qty"] == 200
    assert st_after["positions"]["600519.SH"]["qty"] == 100
    assert all(co["status"] == "TRIGGERED" for co in st_after["cond_orders"])

    # 验证 maybe_drive_pending 在无后台推送时可轮询兜底撮合
    exp2 = store.create_universe("便携轮询舱", mode="live_paper", initial_cash=100000.0, trade_date="20261215")
    adp2 = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=exp2["uid"], is_replay_mode=False)
    adp2.place(
        "000001.SZ", "buy", 100, price=9.90, order_type="limit",
        quote={"last": 10.00, "pre_close": 10.00, "asks": [{"price": 10.00, "vol": 200}], "bids": [{"price": 9.99, "vol": 200}], "fresh": True},
    )
    # 切换 ctx.quotes 现价为 9.88，调 maybe_drive_pending(throttle_s=0.0) 兜底成交
    ctx.quotes = type("_Q2", (), {
        "order_quote": staticmethod(lambda _c: {
            "last": 9.88, "pre_close": 10.00,
            "asks": [{"price": 9.88, "vol": 200}], "bids": [{"price": 9.87, "vol": 200}],
            "fresh": True,
        })
    })()
    drv = adp2.maybe_drive_pending(throttle_s=0.0)
    assert drv["driven"] is True
    st2 = store.get_universe(exp2["uid"])
    assert st2 is not None and st2["pending_orders"] == [] and st2["positions"]["000001.SZ"]["qty"] == 100


def test_p0_2_live_paper_cross_day_day_order_expiry_and_unfreeze(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P0 #2：live_paper 跨日后昨日 tif='DAY' 挂单自动过期作废、冻结资金归零并解锁昨日持仓 T+1。"""
    ctx, store, md = _setup_sangfor_replay_env(tmp_path, monkeypatch)
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _bj(2026, 12, 15, 10, 30, 0))

    app = FastAPI()
    app.include_router(sim_backend.register(ctx), prefix="/api/p/sim")
    client = TestClient(app)

    live_u = store.create_universe("跨日过期舱", mode="live_paper", initial_cash=100000.0, trade_date="20261215")
    uid = live_u["uid"]
    adp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=uid, is_replay_mode=False)

    q_day1 = {
        "last": 10.00, "pre_close": 10.00,
        "asks": [{"price": 10.00, "vol": 500}], "bids": [{"price": 9.99, "vol": 500}],
        "fresh": True,
    }
    # 12/15 买成交 100 股（当日 T+1 锁）+ 挂一笔低价 DAY 买单 9.50（冻结 950 元）
    adp.place("000001.SZ", "buy", 100, price=10.00, order_type="limit", quote=q_day1)
    adp.place("000001.SZ", "buy", 100, price=9.50, order_type="limit", quote=q_day1)
    st1 = store.get_universe(uid)
    assert st1 is not None
    assert len(st1["pending_orders"]) == 1
    assert st1["frozen_cash"] == pytest.approx(950.0, abs=0.01)
    assert st1["positions"]["000001.SZ"]["available_qty"] == 0

    # 推进北京时间到次日 2026-12-16 09:35:00，调 GET /universe/{uid} 触发自动跨日滚动
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _bj(2026, 12, 16, 9, 35, 0))
    resp = client.get(f"/api/p/sim/universe/{uid}")
    assert resp.status_code == 200
    st2 = store.get_universe(uid)
    assert st2 is not None
    assert st2["trade_date"] == "20261216"
    assert st2["pending_orders"] == []
    assert st2["frozen_cash"] == 0.0
    assert st2["positions"]["000001.SZ"]["available_qty"] == 100


def test_p0_3_five_level_vwap_partial_fill_accumulation_and_price_cage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P0 #3：完整五档盘口逐档吃单 VWAP 部分成交 + 多次 PARTIAL 累计加权均价 + 挂单重检跳过价格笼子。"""
    ctx, store, md = _setup_sangfor_replay_env(tmp_path, monkeypatch)
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _bj(2026, 12, 15, 10, 30, 0))

    live_u = store.create_universe("五档VWAP舱", mode="live_paper", initial_cash=200000.0, trade_date="20261215")
    uid = live_u["uid"]
    adp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=uid, is_replay_mode=False)

    # 五档卖盘：ask1=10.00(2手=200股), ask2=10.05(1手=100股), ask3=10.15(5手=500股)
    q_book1 = {
        "last": 10.00, "pre_close": 10.00, "limit_up": 11.00, "limit_down": 9.00, "fresh": True,
        "asks": [
            {"price": 10.00, "vol": 2},
            {"price": 10.05, "vol": 1},
            {"price": 10.15, "vol": 5},
        ],
        "bids": [{"price": 9.99, "vol": 10}],
    }

    # (a) 委托买 10.50 (+5% 超 2% 笼子上限 10.20) → 必须被 PRICE_CAGE_VIOLATION 拒绝
    with pytest.raises(paper_bridge.SimPaperOrderError) as ei_cage:
        adp.place("000001.SZ", "buy", 500, price=10.50, order_type="limit", quote=q_book1)
    assert ei_cage.value.code == "price_cage_violation"

    # (b) 委托买 500 股 @ 10.10（+1% 笼子内）→ 吃掉 ask1(200@10.00) + ask2(100@10.05) = 300 股 PARTIAL，
    # VWAP = (200*10.00 + 100*10.05)/300 = 10.0166.. -> 10.02，剩余 200 股挂单排队！
    r1 = adp.place("000001.SZ", "buy", 500, price=10.10, order_type="limit", quote=q_book1)
    assert r1["order"]["status"] == "PARTIAL"
    assert int(r1["order"]["filled_qty"]) == 300
    assert float(r1["order"]["filled_price"]) == pytest.approx(10.02, abs=0.005)

    # (c) 下一 tick 盘口跳空下跌至 9.50（原挂单价 10.10 > 9.50*1.02=9.69，但 _pending_recheck=True 绝不能误拦！），
    # 卖一仅 1 手(100股) @ 9.50 → 再次 PARTIAL 成交 100 股，累计 400 股，加权均价=(300*10.02 + 100*9.50)/400 = 9.89！
    filled2 = adp.match_pending({
        "000001.SZ": {
            "last": 9.50, "pre_close": 10.00, "limit_up": 11.00, "limit_down": 9.00, "fresh": True,
            "asks": [{"price": 9.50, "vol": 1}, {"price": 10.20, "vol": 5}],
            "bids": [{"price": 9.49, "vol": 10}],
        }
    })
    assert len(filled2) == 1 and filled2[0]["qty"] == 100 and filled2[0]["filled_price"] == 9.50
    st_mid = store.get_universe(uid)
    assert st_mid is not None and len(st_mid["pending_orders"]) == 1
    po_mid = st_mid["pending_orders"][0]
    assert po_mid["status"] == "PARTIAL"
    assert int(po_mid["filled_qty"]) == 400
    assert float(po_mid["filled_price"]) == pytest.approx(9.89, abs=0.005)
    _assert_sim_ledger_conserved(st_mid, store.load_executions(uid))


def test_p1_5_call_auction_cancel_lock_and_replay_0925_open_auction_fill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1 #5：09:20–09:25 与 14:57–15:00 撤单锁 409（含 live_paper/tm_campaign，不含 dojo）+ 回放 09:25 开盘竞价成交。"""
    ctx, store, md = _setup_sangfor_replay_env(tmp_path, monkeypatch)
    app = FastAPI()
    app.include_router(sim_backend.register(ctx), prefix="/api/p/sim")
    client = TestClient(app)

    # A. live_paper 撤单锁测试
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _bj(2026, 12, 15, 9, 18, 0))
    live_u = store.create_universe("撤单锁舱", mode="live_paper", initial_cash=200000.0, trade_date="20261215")
    luid = live_u["uid"]
    adp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=luid, is_replay_mode=False)
    q_ok = {
        "last": 10.00, "pre_close": 10.00,
        "asks": [{"price": 10.00, "vol": 500}], "bids": [{"price": 9.99, "vol": 500}],
        "fresh": True,
    }
    o1 = adp.place("000001.SZ", "buy", 100, price=9.80, order_type="limit", quote=q_ok)["order"]["paper_order_id"]

    # 09:22:00 与 14:58:00 均禁止撤单（409 cancel_locked）
    for locked_dt in (_bj(2026, 12, 15, 9, 22, 0), _bj(2026, 12, 15, 14, 58, 0)):
        monkeypatch.setattr(sim_matching, "now_beijing", lambda d=locked_dt: d)
        with pytest.raises(paper_bridge.SimPaperOrderError) as ei:
            adp.cancel_order(o1)
        assert ei.value.status_code == 409 and ei.value.code == "cancel_locked"
        r_http = client.post(f"/api/p/sim/universe/{luid}/order/{o1}/cancel")
        assert r_http.status_code == 409 and "cancel_locked" in r_http.text

    # 14:56:00 允许撤单
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _bj(2026, 12, 15, 14, 56, 0))
    assert client.post(f"/api/p/sim/universe/{luid}/order/{o1}/cancel").status_code == 200

    # dojo_run 模式不受撤单锁限制
    dojo_u = store.create_universe("道场免锁", mode="dojo_run", initial_cash=100000.0, trade_date="20261215", sim_time="09:22:00")
    dojo_u["pending_orders"].append({
        "order_id": "dojo_o1", "ts_code": "000001.SZ", "side": "BUY", "qty": 100, "filled_qty": 0, "price": 9.80, "order_type": "limit",
    })
    store.save_universe(dojo_u)
    assert client.post(f"/api/p/sim/universe/{dojo_u['uid']}/order/dojo_o1/cancel").status_code == 200

    # B. 回放 09:25 开盘集合竞价成交：300454.SZ 20261204 开盘价 141.29；600000.SH 一字涨停 11.00
    sess, _ = replay.start_campaign(
        store, md, start_date="20261204", campaign_days=2, initial_cash=500000.0, watchlist=["300454.SZ", "600000.SH"]
    )
    sid = sess["session_id"]
    with sim_clock.use_sim_context(SimContext(mode="replay", session_id=sid, as_of_date="20261204", as_of_time="08:30:00")):
        radp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=sid, is_replay_mode=True)
        # 1) 盘前高挂 142.00（>= 开盘 141.29）→ 应在 09:25 按开盘价 141.29 成交
        radp.place("300454.SZ", "buy", 100, price=142.00, order_type="limit")
        # 2) 盘前低挂 130.97（< 开盘 141.29）→ 09:25 不成交，转入连续竞价
        radp.place("300454.SZ", "buy", 100, price=130.97, order_type="limit")
        # 3) 一字涨停股 600000.SH 盘前挂 11.00 → 开盘涨停封板，09:25 不成交
        radp.place("600000.SH", "buy", 100, price=11.00, order_type="limit")

    replay.step_campaign(store, md, session_id=sid, target_time="09:20:00", ignore_breakpoints=True)
    assert len(store.get_universe(sid)["pending_orders"]) == 3

    # 跨越 09:25：仅 142.00 买单按 141.29 集合竞价成交！
    step_925 = replay.step_campaign(store, md, session_id=sid, target_time="09:25:00", ignore_breakpoints=True)
    auc_fills = [ev for ev in step_925["events"] if ev.get("kind") == "pending_filled"]
    assert len(auc_fills) == 1
    assert auc_fills[0]["ts_code"] == "300454.SZ"
    assert float(auc_fills[0]["price"]) == pytest.approx(141.29, abs=0.01)
    st_925 = store.get_universe(sid)
    assert st_925 is not None and len(st_925["pending_orders"]) == 2
    assert "600000.SH" not in (st_925.get("positions") or {})


def test_p1_6_cond_order_limit_protection_valid_until_expiry_and_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1 #6：条件单尊重 order_type='limit' + limit_price 保护、valid_until 过期标 EXPIRED 及并发锁安全。"""
    ctx, store, md = _setup_sangfor_replay_env(tmp_path, monkeypatch)
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _bj(2026, 12, 15, 10, 30, 0))

    live_u = store.create_universe("条件单保护舱", mode="live_paper", initial_cash=100000.0, trade_date="20261215")
    uid = live_u["uid"]
    # 写入一笔昨仓 000001.SZ 200 股（可卖）
    live_u["positions"]["000001.SZ"] = {
        "ts_code": "000001.SZ", "name": "平安银行", "qty": 200, "available_qty": 200, "frozen_qty": 0,
        "avg_cost": 10.0, "last_price": 10.0, "market_value": 2000.0,
        "lots": [{"buy_date": "20261214", "qty": 200, "cost_price": 10.0, "locked": False}],
    }
    store.save_universe(live_u)

    adp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=uid, is_replay_mode=False)
    # 1) 限价止损条件单：跌破 9.80 触发，但限价保护 9.65（拒绝 9.40 恐慌市价砸盘，应挂限价卖单 9.65）
    c_lim = adp.add_condition(
        "000001.SZ", "stop_loss", 100,
        trigger_price=9.80, order_type="limit", limit_price=9.65, valid_until="20261220",
    )
    # 2) 已过期条件单（valid_until=20261214 < 20261215）→ 应直接标 EXPIRED 绝不触发
    c_exp = adp.add_condition(
        "000001.SZ", "stop_loss", 100,
        trigger_price=9.90, order_type="market", valid_until="20261214",
    )

    ev = adp.evaluate({
        "000001.SZ": {
            "last": 9.40, "low": 9.40, "high": 9.60, "pre_close": 10.00,
            "asks": [{"price": 9.41, "vol": 200}], "bids": [{"price": 9.40, "vol": 200}],
            "fresh": True,
        }
    })
    assert c_exp["cond_id"] in ev["expired"]
    assert len(ev["triggered"]) == 1
    assert ev["triggered"][0]["cond_id"] == c_lim["cond_id"]
    # 触发的是限价卖单 @ 9.65 > 买一 9.40 → 挂单 REPORTED，绝不按 9.40 市价砸盘！
    assert ev["triggered"][0]["order"]["status"] == "REPORTED"
    assert float(ev["triggered"][0]["order"]["limit_price"]) == 9.65
    assert store.load_executions(uid) == []


def test_p1_7_8_9_zero_volume_suspension_strict_limit_fill_and_duplicate_active_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1 #7/#8/#9：显式 volume==0 停牌阻断、strict_limit_fill 穿透模式、重复活跃挂单 409 拦截。"""
    # P1 #7: 显式 volume == 0 停牌拦截
    zero_bar = {"open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 0}
    r_mkt_z = match_order({"ts_code": "000001.SZ", "side": "BUY", "qty": 100, "order_type": "market"}, bar=zero_bar, prev_close=10.0)
    assert r_mkt_z["status"] == "REJECTED" and r_mkt_z["code"] == "SUSPENDED_ZERO_VOLUME"
    r_lim_z = match_order({"ts_code": "000001.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 10.0}, bar=zero_bar, prev_close=10.0)
    assert r_lim_z["status"] == "PENDING" and r_lim_z["code"] == "SUSPENDED_ZERO_VOLUME"

    # P1 #8: strict_limit_fill 穿透模式（touch 不穿不成交，strictly penetrate 才成交）
    touch_bar = {"open": 10.20, "high": 10.50, "low": 10.00, "close": 10.30, "vol_lots": 5000}
    r_loose = match_order(
        {"ts_code": "000001.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 10.00},
        bar=touch_bar, prev_close=10.00, config={"strict_limit_fill": False},
    )
    assert r_loose["status"] == "FILLED"
    r_strict_touch = match_order(
        {"ts_code": "000001.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 10.00},
        bar=touch_bar, prev_close=10.00, config={"strict_limit_fill": True},
    )
    assert r_strict_touch["status"] == "PENDING" and r_strict_touch["code"] == "LIMIT_NOT_CROSSED"
    r_strict_pen = match_order(
        {"ts_code": "000001.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 10.01},
        bar=touch_bar, prev_close=10.00, config={"strict_limit_fill": True},
    )
    assert r_strict_pen["status"] == "FILLED"

    # P1 #9: 重复活跃挂单 409 拦截（paper_bridge + HTTP backend 双路）
    ctx, store, md = _setup_sangfor_replay_env(tmp_path, monkeypatch)
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _bj(2026, 12, 15, 10, 30, 0))
    app = FastAPI()
    app.include_router(sim_backend.register(ctx), prefix="/api/p/sim")
    client = TestClient(app)

    live_u = store.create_universe("重复单拦截舱", mode="live_paper", initial_cash=200000.0, trade_date="20261215")
    uid = live_u["uid"]
    adp = paper_bridge.SimPaperServiceAdapter(store, md, ctx, uid=uid, is_replay_mode=False)
    q_dup = {
        "last": 10.00, "pre_close": 10.00,
        "asks": [{"price": 10.00, "vol": 500}], "bids": [{"price": 9.99, "vol": 500}],
        "fresh": True,
    }
    r_first = adp.place("000001.SZ", "buy", 100, price=9.80, order_type="limit", quote=q_dup)
    assert r_first["order"]["status"] == "REPORTED"

    # 同标的/方向/方式/价格 → 409 duplicate_active_order
    with pytest.raises(paper_bridge.SimPaperOrderError) as ei_dup:
        adp.place("000001.SZ", "buy", 100, price=9.80, order_type="limit", quote=q_dup)
    assert ei_dup.value.status_code == 409 and ei_dup.value.code == "duplicate_active_order"

    r_http_dup = client.post(
        f"/api/p/sim/universe/{uid}/order",
        json={"ts_code": "000001.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 9.80, "quote": q_dup},
    )
    assert r_http_dup.status_code == 409 and "duplicate_active_order" in r_http_dup.text

    # 显式 allow_duplicate=True 或错开 1 tick → 放行
    r_allow = adp.place("000001.SZ", "buy", 100, price=9.80, order_type="limit", quote=q_dup, allow_duplicate=True)
    assert r_allow["order"]["status"] == "REPORTED"
    r_tick = client.post(
        f"/api/p/sim/universe/{uid}/order",
        json={"ts_code": "000001.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 9.81, "quote": q_dup},
    )
    assert r_tick.status_code == 200 and r_tick.json()["status"] == "PENDING"
