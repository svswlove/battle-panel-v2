# -*- coding: utf-8 -*-
"""全市场 4 档涨跌分布、自适应涨跌停与炸板率（方案A）及回放防未来态单测。"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.intraday import backend, breadth_dist as bd


def _q(price: float, pre: float, high: float | None = None, vol: float = 1000.0) -> Dict[str, Any]:
    return {
        "price": price,
        "pre_close": pre,
        "high": price if high is None else high,
        "open": pre,
        "volume": vol,
        "amount": vol * price * 100.0,
    }


def test_compute_breadth_distribution_partitions_and_adaptive_limits() -> None:
    names = {
        "600000.SH": "浦发银行",
        "000001.SZ": "平安银行",
        "600100.SH": "同方股份",
        "000100.SZ": "TCL科技",
        "600200.SH": "*ST示例",
        "300001.SZ": "特锐德",
        "300002.SZ": "ST创业",
        "688001.SH": "华兴源创",
        "830799.BJ": "艾融软件",
        "301999.SZ": "N新股首日",
        "600300.SH": "维维股份",
        "000300.SZ": "维维深股",
        "002001.SZ": "新和成",
        "002002.SZ": "鸿达兴业",
    }
    quotes = {
        # 上涨 4 档边界与封板/炸板
        "600000.SH": _q(10.15, 10.00),              # +1.50% -> 0-3%
        "000001.SZ": _q(10.30, 10.00),              # +3.00% -> 3-5%
        "600100.SH": _q(10.55, 10.00, high=11.00),  # +5.50% -> 5-7%, 曾触 10% 涨停炸板!
        "000100.SZ": _q(11.00, 10.00, high=11.00),  # +10.00% -> >=7%, 主板封板
        "600200.SH": _q(10.50, 10.00, high=10.50),  # +5.00% -> 5-7%, 主板 ST 5% 涨停 (计入 st_limit_up)
        "300001.SZ": _q(12.00, 10.00, high=12.00),  # +20.00% -> >=7%, 创业板 20% 封板
        "300002.SZ": _q(10.60, 10.00, high=10.60),  # +6.00% -> 5-7%, 创业板 ST 仍为 20% 限制，不得误判 5% 涨停!
        "688001.SH": _q(11.20, 10.00, high=12.00),  # +12.00% -> >=7%, 科创板 20% 触板炸板!
        "830799.BJ": _q(13.00, 10.00, high=13.00),  # +30.00% -> >=7%, 北交所 30% 封板
        "301999.SZ": _q(25.00, 10.00, high=28.00),  # +150% -> >=7%, N新股不计涨停/炸板
        # 平盘
        "600300.SH": _q(10.00, 10.00),
        # 下跌与跌停
        "000300.SZ": _q(9.80, 10.00),               # -2.00% -> 0-3% down
        "002001.SZ": _q(9.40, 10.00),               # -6.00% -> 5-7% down
        "002002.SZ": _q(9.00, 10.00),               # -10.00% -> >=7% down, 主板跌停
        # 应被剔除的指数、ETF 与全天停牌零成交记录
        "000001.SH": _q(3300.0, 3280.0),
        "880005.SH": _q(3100.0, 3000.0),
        "510300.SH": _q(4.05, 4.00),
        "159915.SZ": _q(2.15, 2.10),
        "600999.SH": {"price": 10.0, "pre_close": 10.0, "open": 0.0, "high": 0.0, "volume": 0.0, "amount": 0.0},
    }

    res = bd.compute_breadth_distribution(quotes, names, trade_date="20261225", asof="2026-12-25 14:35:00")
    assert res["ok"] is True and res["available"] is True
    assert res["up"] == 10 and res["flat"] == 1 and res["down"] == 3
    assert res["total"] == 14

    tiers = {t["key"]: t for t in res["tiers"]}
    assert sum(t["up"] for t in res["tiers"]) == res["up"]
    assert sum(t["down"] for t in res["tiers"]) == res["down"]
    assert tiers["0_3"] == {"key": "0_3", "label": "0–3%", "up": 1, "down": 1}
    assert tiers["3_5"] == {"key": "3_5", "label": "3–5%", "up": 1, "down": 0}
    assert tiers["5_7"] == {"key": "5_7", "label": "5–7%", "up": 3, "down": 1}
    assert tiers["7p"] == {"key": "7p", "label": "≥7%", "up": 5, "down": 1}

    # 非 ST 涨停：000100.SZ + 300001.SZ + 830799.BJ = 3；炸板：600100.SH + 688001.SH = 2；曾涨停 = 5
    assert res["limit_up"] == 3
    assert res["zt_ever"] == 5
    assert res["broken"] == 2
    assert res["broken_rate"] == 40.0
    assert res["seal_rate"] == 60.0
    # 主板 ST 涨停 = 1 (600200.SH)，创业板 ST +6% 未达 20% 不计入 ST 涨停
    assert res["st_limit_up"] == 1
    assert res["limit_up_incl_st"] == 4
    assert res["limit_down"] == 1


def test_edge_cases_delist_10pct_missing_name_ipo_and_dirty_high_tick() -> None:
    names = {
        "600700.SH": "某退市股",    # 主板退市整理期（无 ST）：限幅 10%，+5% 不得误判为涨停
        "600701.SH": "退市封板",    # 主板退市整理期 +10% 涨停 -> 归入风险警示计数，不混入非 ST 880006 口径
        "600800.SH": "正常主板",    # 脏高点 high=11.80 超出 10% 涨停价 11.00 -> 剔除触板，不虚增炸板
    }
    quotes = {
        "600700.SH": _q(10.50, 10.00, high=10.50),
        "600701.SH": _q(11.00, 10.00, high=11.00),
        "600800.SH": _q(10.30, 10.00, high=11.80),
        "601999.SH": _q(18.00, 10.00, high=19.50),  # 首日上市新股（静态 stock_names 缺名）+80%，不得计入涨停/炸板
    }
    res = bd.compute_breadth_distribution(quotes, names, trade_date="20261225")
    assert res["available"] is True
    assert res["up"] == 4 and res["total"] == 4
    assert res["limit_up"] == 0 and res["zt_ever"] == 0 and res["broken"] == 0
    assert res["st_limit_up"] == 1  # 仅 600701.SH (+10%) 计入风险股涨停，600700.SH (+5%) 不误计


def test_breadth_dist_endpoint_live_and_sim_replay_isolation() -> None:
    class _StubSim:
        def __init__(self, replay: bool) -> None:
            self._replay = replay

        def is_replay(self) -> bool:
            return self._replay

    class _StubQuotes:
        def __init__(self) -> None:
            self.snap_calls = 0

        def live_snapshot(self, codes: Any = None, **kwargs: Any) -> Dict[str, Any]:
            self.snap_calls += 1
            return {
                "trade_date": "20261225",
                "asof": "2026-12-25 15:00:00",
                "phase": "post_close",
                "source": "stub:tdx",
                "quotes": {
                    "600519.SH": _q(1540.0, 1500.0),
                    "000858.SZ": _q(133.0, 140.0),
                },
            }

    class _StubCtx:
        def __init__(self, replay: bool) -> None:
            self.sim = _StubSim(replay)
            self.quotes = _StubQuotes()
            self.manifest = type("M", (), {"panel_read": ("amv_live_sector_track",)})()

        def json_read(self, name: str) -> Dict[str, Any]:
            return {"names": {"600519": "贵州茅台", "000858": "五粮液"}}

    live_ctx = _StubCtx(replay=False)
    app_live = FastAPI()
    app_live.include_router(backend.register(live_ctx), prefix="/api/p/intraday")
    r_live = TestClient(app_live).get("/api/p/intraday/breadth-dist").json()
    assert r_live["ok"] is True and r_live["available"] is True and r_live["sim_replay"] is False
    assert r_live["total"] == 2 and r_live["up"] == 1 and r_live["down"] == 1
    assert live_ctx.quotes.snap_calls == 1

    # 回放态硬隔离：不调 live_snapshot，不泄漏实盘当日快照
    sim_ctx = _StubCtx(replay=True)
    app_sim = FastAPI()
    app_sim.include_router(backend.register(sim_ctx), prefix="/api/p/intraday")
    r_sim = TestClient(app_sim).get("/api/p/intraday/breadth-dist").json()
    assert r_sim["ok"] is True and r_sim["available"] is False and r_sim["sim_replay"] is True
    assert sim_ctx.quotes.snap_calls == 0


def test_non_trading_and_preopen_fallback_to_expected_data_date_only_outside_intraday() -> None:
    class _Clock:
        def __init__(self, phase: str, exp: str) -> None:
            self._phase = phase
            self._exp = exp

        def market_phase(self) -> str:
            return self._phase

        def expected_data_date8(self) -> str:
            return self._exp

    class _WeekendQuotes:
        def live_snapshot(self, codes: Any = None, **kw: Any) -> Dict[str, Any]:
            if kw.get("for_date") == "20261225":
                return {
                    "trade_date": "20261225",
                    "asof": "2026-12-25 15:00:30",
                    "phase": "non_trading",
                    "source": "live_quotes:disk",
                    "quotes": {"600519.SH": _q(1540.0, 1500.0)},
                }
            return {"trade_date": "20261226", "quotes": {}}

    class _WeekendCtx:
        def __init__(self, phase: str) -> None:
            self.sim = type("S", (), {"is_replay": lambda self: False})()
            self.trade_clock = _Clock(phase, "20261225")
            self.quotes = _WeekendQuotes()

        def json_read(self, name: str) -> Dict[str, Any]:
            return {"names": {"600519": "贵州茅台"}}

    # 周末 / 盘前 00:00-09:24 回退最近收盘日磁盘快照（与 breadth_880 对齐）
    w_res = bd.build_breadth_dist_response(_WeekendCtx("non_trading"), sim_replay=False)
    assert w_res["available"] is True and w_res["trade_date"] == "20261225" and w_res["total"] == 1

    # 盘中时段若当日快照尚空，绝不回退昨日收盘快照充当今日盘中
    intra_res = bd.build_breadth_dist_response(_WeekendCtx("intraday"), sim_replay=False)
    assert intra_res["available"] is False
