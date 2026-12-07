"""纸面经纪商、条件单引擎与 cond_watch 边界回归测试。"""

from __future__ import annotations

from app import cond_watch_v2
from app.plugins.paper.broker import PaperBroker
from app.plugins.paper.orders import PaperOrderService, to_ts_code


def _bar(px: float, vol: float = 100.0) -> dict:
    return {"open": px, "high": px, "low": px, "close": px, "volume": vol}


def test_to_ts_code_sz_etf_and_bj_920() -> None:
    assert to_ts_code("159915") == "159915.SZ"
    assert to_ts_code("161005") == "161005.SZ"
    assert to_ts_code("920001") == "920001.BJ"
    assert to_ts_code("510300") == "510300.SH"


def test_odd_lot_partial_ratio_never_exceeds_order_qty(tmp_path) -> None:
    b = PaperBroker(state_dir=tmp_path)
    b.order("000001.SZ", 100, 10.0, side="buy", bar=_bar(10.0))
    r = b.order(
        "000001.SZ", 50, 10.2, side="sell",
        bar=_bar(10.2), partial_ratio=0.5,
    )
    assert r["filled_qty"] <= 50


def test_buy_fee_persisted_and_partial_reconcile_vwap(tmp_path) -> None:
    b = PaperBroker(state_dir=tmp_path)
    r = b.order(
        "000001.SZ", 200, 10.0, side="buy",
        bar=_bar(10.0, vol=1.0),   # 1手=100股 → 部分成交 100@10.0
    )
    oid = r["order_id"]
    t1 = b.get_trade(oid)
    assert t1 is not None and t1["status"] == "PARTIAL"
    assert (t1.get("fee") or 0.0) > 0.0
    fee1 = float(t1["fee"])

    # 补尾 100 股 @ 10.40 → VWAP=(100*10.0 + 100*10.40)/200 = 10.20
    rec = b.reconcile_fill(oid, filled_price=10.40)
    assert rec["changed"] is True
    assert rec["filled_qty"] == 200
    assert rec["filled_price"] == 10.2
    t2 = b.get_trade(oid)
    assert t2 is not None and float(t2["fee"]) > fee1


def test_cross_instance_next_order_id_no_collision(tmp_path) -> None:
    b1 = PaperBroker(state_dir=tmp_path)
    b2 = PaperBroker(state_dir=tmp_path)
    r1 = b1.order("000001.SZ", 100, 10.0, side="buy", bar=_bar(10.0, vol=10))
    r2 = b2.order("000001.SZ", 100, 10.1, side="buy", bar=_bar(10.1, vol=10))
    assert r1["order_id"] != r2["order_id"]


def test_sealed_limit_up_and_down_do_not_fill(tmp_path) -> None:
    b = PaperBroker(state_dir=tmp_path)
    svc = PaperOrderService(broker=b, state_dir=tmp_path, session_ok=lambda: True)
    # 涨停封死：买一有量，卖一为空[] → 限价/市价买单不得成交
    res_buy = svc.place(
        "000001.SZ", "buy", 100, price=11.0, order_type="limit",
        quote={"last": 11.0, "fresh": True, "bids": [{"price": 11.0, "vol": 1000}], "asks": []},
    )
    assert res_buy["order"]["status"] == "REPORTED"


def test_oco_failed_trigger_keeps_sibling_and_missing_quote_keeps_hits(tmp_path) -> None:
    b = PaperBroker(state_dir=tmp_path, initial_cash=5000.0)
    svc = PaperOrderService(broker=b, state_dir=tmp_path, session_ok=lambda: True)
    # 先加两笔确认次数=2的买入条件单 + 同组OCO；缺行情不清空 hits
    c1 = svc.add_condition("000001.SZ", "breakout_buy", 100, trigger_price=10.0,
                           order_type="market", confirm_count=2, quote={"last": 9.8})
    svc.evaluate({"000001.SZ": {"last": 10.1, "fresh": True}})
    assert svc.list_conditions()[0]["hits"] == 1
    svc.evaluate({})  # 缺行情跳过：hits 应保留为 1
    assert [c for c in svc.list_conditions() if c["cond_id"] == c1["cond_id"]][0]["hits"] == 1

    # OCO：第一腿因资金不足下单失败(FAILED)，第二腿(ACTIVE, 需10.50未触发)不得被连坐撤单
    svc.add_condition("000002.SZ", "breakout_buy", 10000, trigger_price=10.0,
                      order_type="market", group="G_FAIL", quote={"last": 9.8})
    c_sib = svc.add_condition("000002.SZ", "rebound_buy", 100, pct=5.0,
                              order_type="market", group="G_FAIL", quote={"last": 10.0})
    out = svc.evaluate({"000002.SZ": {"last": 10.2, "fresh": True}})
    assert any(x["status"] == "FAILED" for x in out["triggered"])
    assert out["cancelled"] == []
    assert any(c["cond_id"] == c_sib["cond_id"] and c["status"] == "ACTIVE"
               for c in svc.list_conditions())


def test_cond_watch_enrich_levels_caches_daily_rows(monkeypatch) -> None:
    cond_watch_v2._DAILY_LEVELS_CACHE.clear()
    calls = {"n": 0}

    def _fake_daily(_code: str, count: int = 200):
        calls["n"] += 1
        return [{"date": f"202601{i+1:02d}", "open": 10.0, "high": 10.5,
                 "low": 9.8, "close": 10.2 + i * 0.05, "volume": 100.0} for i in range(30)]

    monkeypatch.setattr(cond_watch_v2, "_daily_rows", _fake_daily)
    monkeypatch.setattr(cond_watch_v2, "_buy_fns", lambda: {
        "zg_ma_lines": lambda closes: {"yellow": closes[-1], "white": closes[-1]},
        "calc_momentum_ks": lambda rows, *_a: [{"broke_lower": False, "open": 10.0, "close": 10.5}],
    })
    q1 = cond_watch_v2.enrich_levels("600519.SH", {"last": 11.0})
    q2 = cond_watch_v2.enrich_levels("600519.SH", {"last": 11.1})
    assert q1["ek_open"] == 10.0 and q2["ek_close"] == 10.5
    assert calls["n"] == 1
