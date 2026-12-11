# -*- coding: utf-8 -*-
"""独立扩展行情门面（quotes_ex.py / MacExClient 7727）单元测试。"""
from __future__ import annotations

import sys
from datetime import time as dt_time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import quotes as Q  # noqa: E402
from app.core import quotes_ex as QX  # noqa: E402


class _FakeMacExClient:
    def __init__(self, timeout: float = 4.0) -> None:
        self.timeout = timeout
        self.closed = False

    def __enter__(self) -> "_FakeMacExClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.closed = True

    def goods_quotes(self, pairs: list[tuple[int, str]]) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(
                market=m,
                code=cd,
                name="道琼斯" if cd == "A_DJI" else cd,
                fields={"pre_close": 50000.0, "close": 49500.0} if cd == "A_DJI" else {"pre_close": 0.0, "close": 0.0},
            )
            for m, cd in pairs
        ]

    def goods_tick_chart(self, market: int, code: str) -> SimpleNamespace:
        if code == "A_DJI":
            return SimpleNamespace(
                name="道琼斯",
                pre_close=50000.0,
                close=49500.0,
                charts=[
                    SimpleNamespace(time=dt_time(22, 30), price=49900.0),
                    SimpleNamespace(time=dt_time(22, 31), price=49500.0),
                ],
            )
        if code == "A_IXIC":
            return SimpleNamespace(
                name="纳斯达克综合",
                pre_close=23334.0,
                close=0.0,
                charts=[SimpleNamespace(time=dt_time(22, 30), price=23334.0)],
            )
        raise RuntimeError("boom")


def test_global_ex_ticks_normalizes_and_isolates_ashare_client() -> None:
    sentinel = object()
    old_client = Q._CLIENT
    Q._CLIENT = sentinel
    try:
        res = Q.global_ex_ticks(("A_DJI", "A_IXIC", "BAD"), client_factory=_FakeMacExClient)
        assert Q._CLIENT is sentinel, "扩展行情绝不可触碰 A 股 7709 单例客户端"
        assert Q.quotes_ex._EX_LOCK is not Q._LOCK if hasattr(Q, "quotes_ex") else QX._EX_LOCK is not Q._LOCK
    finally:
        Q._CLIENT = old_client

    assert "A_DJI" in res
    assert res["A_DJI"]["ok"] is True
    assert res["A_DJI"]["pre_close"] == 50000.0
    assert res["A_DJI"]["last_price"] == 49500.0
    assert res["A_DJI"]["n_pts"] == 2
    assert res["A_DJI"]["points"] == [{"t": "22:30", "price": 49900.0}, {"t": "22:31", "price": 49500.0}]

    assert "A_IXIC" in res
    assert res["A_IXIC"]["n_pts"] == 1
    assert "BAD" not in res


def test_global_ex_ticks_degrades_gracefully_on_connect_error() -> None:
    def _boom(timeout: float) -> object:
        raise OSError("7727 unreachable")

    res = QX.global_ex_ticks(("A_DJI",), client_factory=_boom)
    assert res == {}
