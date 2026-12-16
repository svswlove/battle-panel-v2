# -*- coding: utf-8 -*-
"""app/shared/ashare_matching.py 全量单测与对抗用例。"""
from __future__ import annotations

import ast
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pytest

from app.shared import ashare_matching as am

ROOT = Path(__file__).resolve().parents[2]
KERNEL_PATH = ROOT / "app" / "shared" / "ashare_matching.py"


# ============================================================ 0. 纯度与导出契约守门


def test_kernel_is_pure_stdlib_zero_io_zero_app_imports() -> None:
    """内核只能 import stdlib（datetime/decimal/math/typing），零文件 IO/DB/HTTP/app.*。"""
    src = KERNEL_PATH.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(KERNEL_PATH))
    allowed_roots = {"__future__", "datetime", "decimal", "math", "typing"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                assert root in allowed_roots, f"禁止导入: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root = mod.split(".", 1)[0]
            assert root in allowed_roots, f"禁止 from 导入: {mod}"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id != "open", "纯计算内核禁止调用 open()"


def test_all_contract_symbols_exported() -> None:
    expected = {
        "ETF_PREFIXES",
        "CHINEXT_STAR_PREFIXES",
        "BJ_PREFIXES",
        "normalize_ts_code",
        "is_etf",
        "price_decimals",
        "tick_size",
        "round_price",
        "price_limit_ratio",
        "calc_limit_prices",
        "calc_fees",
        "TZ_SH",
        "now_beijing",
        "parse_hms_seconds",
        "parse_date8",
        "classify_session",
        "is_trading_session",
        "can_cancel_order",
        "is_bar_in_trading_session",
        "check_price_cage",
        "normalize_order_book",
        "is_limit_up_sealed",
        "is_limit_down_sealed",
        "match_order_book",
        "bar_volume_shares",
        "match_historical_bar",
        "match_open_auction",
    }
    exported = set(am.__all__)
    missing = expected - exported
    assert not missing, f"__all__ 缺少导出符号: {sorted(missing)}"
    for sym in expected:
        assert hasattr(am, sym), f"模块缺少属性: {sym}"


# ============================================================ 1. 代码 / Tick / 涨跌停


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("600519", "600519.SH"),
        ("510300", "510300.SH"),
        ("588000", "588000.SH"),
        ("000001", "000001.SZ"),
        ("159915", "159915.SZ"),
        ("161005", "161005.SZ"),
        ("300750", "300750.SZ"),
        ("920001", "920001.BJ"),
        ("830799", "830799.BJ"),
        ("430047", "430047.BJ"),
        ("600519.sh", "600519.SH"),
        ("  sz159915 ", "159915.SZ"),
        ("SH688981", "688981.SH"),
    ],
)
def test_normalize_ts_code(raw: str, expected: str) -> None:
    assert am.normalize_ts_code(raw) == expected


def test_etf_decimals_and_tick_size() -> None:
    for code in ("510300.SH", "560050.SH", "588000.SH", "159915.SZ"):
        assert am.is_etf(code) is True
        assert am.price_decimals(code) == 3
        assert am.tick_size(code) == 0.001

    for code in ("600519.SH", "000001.SZ", "300750.SZ", "688981.SH", "920001.BJ"):
        assert am.is_etf(code) is False
        assert am.price_decimals(code) == 2
        assert am.tick_size(code) == 0.01

    # 非 ETF 的 1/5 开头场内基金/可转债：默认 0.01，broad_fund=True 才 0.001
    for code in ("161005.SZ", "501018.SH", "113050.SH"):
        assert am.is_etf(code) is False
        assert am.tick_size(code) == 0.01
        assert am.tick_size(code, broad_fund=True) == 0.001


def test_round_price_half_up() -> None:
    # 银行家舍入中 10.005 / 10.025 往往向偶数舍入，A 股必须 ROUND_HALF_UP
    assert am.round_price(10.005, "600519.SH") == 10.01
    assert am.round_price(10.015, "600519.SH") == 10.02
    assert am.round_price(10.025, "600519.SH") == 10.03
    assert am.round_price(1.0005, "510300.SH") == 1.001
    assert am.round_price(1.0025, "510300.SH") == 1.003
    assert am.round_price(10.5, decimals=0) == 11.0


def test_price_limit_ratio_and_calc_limit_prices() -> None:
    assert am.price_limit_ratio("920001.BJ") == 0.30
    assert am.price_limit_ratio("830799.BJ") == 0.30
    assert am.price_limit_ratio("430047.BJ") == 0.30
    assert am.price_limit_ratio("300750.SZ") == 0.20
    assert am.price_limit_ratio("301001.SZ") == 0.20
    assert am.price_limit_ratio("688981.SH") == 0.20
    assert am.price_limit_ratio("588000.SH") == 0.20
    assert am.price_limit_ratio("600000.SH", "*ST示例") == 0.05
    assert am.price_limit_ratio("000001.SZ", "退市示例") == 0.05
    assert am.price_limit_ratio("600519.SH", "贵州茅台") == 0.10

    assert am.calc_limit_prices(10.00, "600519.SH") == (11.00, 9.00)
    assert am.calc_limit_prices(10.00, "300750.SZ") == (12.00, 8.00)
    assert am.calc_limit_prices(10.00, "920001.BJ") == (13.00, 7.00)
    assert am.calc_limit_prices(10.00, "600000.SH", "ST样本") == (10.50, 9.50)
    assert am.calc_limit_prices(1.000, "588000.SH") == (1.200, 0.800)
    assert am.calc_limit_prices(0.01, "600519.SH")[1] >= 0.01

    with pytest.raises(ValueError):
        am.calc_limit_prices(0.0, "600519.SH")
    with pytest.raises(ValueError):
        am.calc_limit_prices(-5.0, "600519.SH")


# ============================================================ 2. 统一费用引擎


def test_calc_fees_etf_exempt_from_stamp_duty() -> None:
    # 股票买入：佣金万 1 + 过户万 0.1，印花税为 0
    f_buy = am.calc_fees("BUY", 100000.0, "600519.SH")
    assert f_buy == {"commission": 10.0, "stamp_duty": 0.0, "transfer_fee": 1.0, "total": 11.0}

    # 股票卖出：收万 5 印花税
    f_sell = am.calc_fees("SELL", 100000.0, "600519.SH")
    assert f_sell == {"commission": 10.0, "stamp_duty": 50.0, "transfer_fee": 1.0, "total": 61.0}

    # ETF 卖出：印花税恒为 0.0（核心红线！）
    for etf in ("510300.SH", "560050.SH", "588000.SH", "159915.SZ"):
        f_etf = am.calc_fees("SELL", 100000.0, etf)
        assert f_etf["stamp_duty"] == 0.0, f"{etf} 卖出不得收印花税"
        assert f_etf["total"] == 11.0

    # 最低佣金保底 + 零金额兜底
    f_min = am.calc_fees("BUY", 1000.0, "600519.SH", min_commission=5.0)
    assert f_min["commission"] == 5.0
    assert am.calc_fees("SELL", 0.0, "600519.SH") == {
        "commission": 0.0,
        "stamp_duty": 0.0,
        "transfer_fee": 0.0,
        "total": 0.0,
    }


# ============================================================ 3. 北京时间交易时段与集合竞价状态机


def test_time_and_date_parsers() -> None:
    assert am.TZ_SH == timezone(timedelta(hours=8))
    assert am.now_beijing().tzinfo == am.TZ_SH

    assert am.parse_hms_seconds("09:30:00") == 9 * 3600 + 30 * 60
    assert am.parse_hms_seconds("14:57") == 14 * 3600 + 57 * 60
    assert am.parse_hms_seconds("2026-12-15 14:59:59") == 14 * 3600 + 59 * 60 + 59
    assert am.parse_hms_seconds("2026-12-15T09:20:05+08:00") == 9 * 3600 + 20 * 60 + 5
    assert am.parse_hms_seconds(930) == 9 * 3600 + 30 * 60
    assert am.parse_hms_seconds(1457) == 14 * 3600 + 57 * 60
    assert am.parse_hms_seconds(time(11, 30, 0)) == 11 * 3600 + 30 * 60
    assert am.parse_hms_seconds(datetime(2026, 12, 15, 13, 0, 1)) == 13 * 3600 + 1
    assert am.parse_hms_seconds(None) is None
    assert am.parse_hms_seconds("") is None
    assert am.parse_hms_seconds("25:00:00") is None
    assert am.parse_hms_seconds(True) is None

    assert am.parse_date8("20261215") == date(2026, 12, 15)
    assert am.parse_date8("2026-12-15") == date(2026, 12, 15)
    assert am.parse_date8(date(2026, 12, 15)) == date(2026, 12, 15)
    assert am.parse_date8(datetime(2026, 12, 15, 10, 0)) == date(2026, 12, 15)
    assert am.parse_date8("20260230") is None
    assert am.parse_date8("") is None


@pytest.mark.parametrize(
    "hms,expected_session,can_cont,can_open,can_cancel,is_auction",
    [
        ("09:14:59", "PRE_OPEN", False, False, True, False),
        ("09:15:00", "OPEN_AUCTION_CANCELABLE", False, False, True, True),
        ("09:19:59", "OPEN_AUCTION_CANCELABLE", False, False, True, True),
        ("09:20:00", "OPEN_AUCTION_LOCKED", False, False, False, True),
        ("09:24:59", "OPEN_AUCTION_LOCKED", False, False, False, True),
        ("09:25:00", "OPEN_AUCTION_SETTLED", False, True, True, True),
        ("09:29:59", "OPEN_AUCTION_SETTLED", False, True, True, True),
        ("09:30:00", "CONTINUOUS_AM", True, False, True, False),
        ("11:29:59", "CONTINUOUS_AM", True, False, True, False),
        ("11:30:00", "MIDDAY_BREAK", False, False, True, False),
        ("12:59:59", "MIDDAY_BREAK", False, False, True, False),
        ("13:00:00", "CONTINUOUS_PM", True, False, True, False),
        ("14:56:59", "CONTINUOUS_PM", True, False, True, False),
        ("14:57:00", "CLOSE_AUCTION_LOCKED", True, False, False, True),
        ("14:59:59", "CLOSE_AUCTION_LOCKED", True, False, False, True),
        ("15:00:00", "POST_CLOSE", False, False, True, False),
        ("23:50:00", "POST_CLOSE", False, False, True, False),
    ],
)
def test_classify_session_full_matrix(
    hms: str,
    expected_session: str,
    can_cont: bool,
    can_open: bool,
    can_cancel: bool,
    is_auction: bool,
) -> None:
    # 2026-12-15 为周二（工作日）
    info = am.classify_session(hms, "20261215")
    assert info["session"] == expected_session
    assert info["can_match_continuous"] is can_cont
    assert info["can_match_open_auction"] is can_open
    assert info["can_cancel"] is can_cancel
    assert info["is_call_auction"] is is_auction
    if expected_session == "OPEN_AUCTION_LOCKED":
        assert "09:20–09:25" in info["reason"]
    if expected_session == "CLOSE_AUCTION_LOCKED":
        assert "14:57–15:00" in info["reason"]


def test_session_weekend_holiday_and_fail_open() -> None:
    # 周六/周日先拦截，即使 trading_day_checker 抛异常也必须判 WEEKEND
    def _boom(_d: date) -> bool:
        raise RuntimeError("calendar down")

    sat = am.classify_session("10:00:00", "20261212", trading_day_checker=_boom)
    assert sat["session"] == "WEEKEND" and sat["can_match_continuous"] is False

    # 工作日节假日拦截
    hol = am.classify_session("10:00:00", "20261001", trading_day_checker=lambda _d: False)
    assert hol["session"] == "HOLIDAY" and hol["can_match_continuous"] is False

    # 工作日 checker 异常 fail-open
    work = am.classify_session("10:00:00", "20261215", trading_day_checker=_boom)
    assert work["session"] == "CONTINUOUS_AM" and work["can_match_continuous"] is True

    # is_trading_session & can_cancel_order & is_bar_in_trading_session
    assert am.is_trading_session("14:59:59", "20261215")[0] is True
    assert am.is_trading_session("15:00:00", "20261215")[0] is False
    assert am.is_trading_session("09:25:00", "20261215", allow_call_auction=False)[0] is False
    assert am.is_trading_session("09:25:00", "20261215", allow_call_auction=True)[0] is True

    assert am.can_cancel_order("09:20:00", "20261215")[0] is False
    assert am.can_cancel_order("09:25:00", "20261215")[0] is True
    assert am.can_cancel_order("14:57:00", "20261215")[0] is False
    assert am.can_cancel_order("14:59:59", "20261215")[0] is False
    assert am.can_cancel_order("15:00:00", "20261215")[0] is True

    assert am.is_bar_in_trading_session(929) is False
    assert am.is_bar_in_trading_session(930) is True
    assert am.is_bar_in_trading_session(1130) is True
    assert am.is_bar_in_trading_session(1131) is False
    assert am.is_bar_in_trading_session(1259) is False
    assert am.is_bar_in_trading_session(1300) is True
    assert am.is_bar_in_trading_session(1500) is True
    assert am.is_bar_in_trading_session(1501) is False


# ============================================================ 4. 2% 连续竞价价格笼子


def test_price_cage_buy_sell_and_10_tick_rule() -> None:
    q = {"asks": [{"price": 10.00, "vol": 10}], "bids": [{"price": 9.99, "vol": 10}], "last": 10.00}
    # BUY 基准 ask1=10.00 → 上限 10.20
    assert am.check_price_cage("BUY", 10.20, quote=q, ts_code="600519.SH")[0] is True
    ok, msg = am.check_price_cage("BUY", 10.21, quote=q, ts_code="600519.SH")
    assert ok is False and "10.2" in msg

    # SELL 基准 bid1=9.99 → 下限 9.99 * 0.98 = 9.7902 -> 9.79
    assert am.check_price_cage("SELL", 9.79, quote=q, ts_code="600519.SH")[0] is True
    assert am.check_price_cage("SELL", 9.78, quote=q, ts_code="600519.SH")[0] is False

    # 低价股触发 10 * tick 规则：base=2.00，2% 仅 0.04 < 10*0.01=0.10 → 上限 2.10 / 下限 1.90
    q_low = {"last": 2.00}
    assert am.check_price_cage("BUY", 2.10, quote=q_low, ts_code="600000.SH")[0] is True
    assert am.check_price_cage("BUY", 2.11, quote=q_low, ts_code="600000.SH")[0] is False
    assert am.check_price_cage("SELL", 1.90, quote=q_low, ts_code="600000.SH")[0] is True
    assert am.check_price_cage("SELL", 1.89, quote=q_low, ts_code="600000.SH")[0] is False

    # 集合竞价 / non-strict / 无基准价放行
    assert am.check_price_cage("BUY", 11.00, quote=q, ts_code="600519.SH", is_call_auction=True)[0] is True
    assert am.check_price_cage("BUY", 11.00, quote=q, ts_code="600519.SH", strict=False)[0] is True
    assert am.check_price_cage("BUY", 11.00, quote={}, ref_price=0.0, ts_code="600519.SH")[0] is True


# ============================================================ 5. 五档盘口归一化与逐档 VWAP 撮合


def test_normalize_order_book_units_and_sealed_detection() -> None:
    # 结构化盘口：默认 vol 为手（×100），vol<=0 跳过，vol=None 不限量，最多 5 档
    q_struct = {
        "last": 10.00,
        "asks": [
            {"price": 10.02, "vol": 3},
            {"price": 10.01, "vol": 2},
            {"price": 10.03, "vol": 0},  # 空档跳过
            {"price": 10.04, "vol": None},  # 不限量
            {"price": 10.05, "vol_shares": 500},
            {"price": 10.06, "vol": 10},  # 第 6 档忽略
        ],
        "bids": [{"price": 9.99, "vol": 5}],
    }
    bk = am.normalize_order_book(q_struct)
    assert [(lv["price"], lv["vol_shares"]) for lv in bk["asks"]] == [
        (10.01, 200),
        (10.02, 300),
        (10.04, None),
        (10.05, 500),
    ]
    assert bk["bids"] == [{"price": 9.99, "vol_shares": 500}]
    assert am.is_limit_up_sealed(bk) is False
    assert am.is_limit_down_sealed(bk) is False

    # 平铺盘口 + vol_unit="shares"
    q_flat = {
        "last": 10.00,
        "vol_unit": "shares",
        "ask1_p": 10.01, "ask1_v": 200,
        "ask2_p": 10.02, "ask2_v": 300,
        "bid1_p": 9.99, "bid1_v": 400,
    }
    bk_f = am.normalize_order_book(q_flat)
    assert bk_f["asks"] == [{"price": 10.01, "vol_shares": 200}, {"price": 10.02, "vol_shares": 300}]
    assert bk_f["bids"] == [{"price": 9.99, "vol_shares": 400}]

    # 涨停封板：asks 显式空 + bids 有量；或平铺 ask1_v=0 且触及涨停
    assert am.is_limit_up_sealed({"last": 11.0, "asks": [], "bids": [{"price": 11.0, "vol": 100}]}) is True
    assert am.is_limit_up_sealed({"last": 11.0, "limit_up": 11.0, "ask1_p": 0.0, "ask1_v": 0}) is True
    # 跌停封板
    assert am.is_limit_down_sealed({"last": 9.0, "bids": [], "asks": [{"price": 9.0, "vol": 100}]}) is True
    # 极简行情（无 asks/bids 字段）不误判封板
    assert am.is_limit_up_sealed({"last": 11.0, "limit_up": 11.0}) is False


def test_match_order_book_vwap_partial_cage_stale_and_sealed() -> None:
    q = {
        "last": 10.00,
        "fresh": True,
        "asks": [
            {"price": 10.00, "vol": 2},  # 200 股
            {"price": 10.05, "vol": 3},  # 300 股
            {"price": 10.10, "vol": 5},  # 500 股
        ],
        "bids": [
            {"price": 9.98, "vol": 2},
            {"price": 9.95, "vol": 3},
        ],
    }

    # 逐档吃单精确 VWAP：买 500 股限价 10.05 → 200@10.00 + 300@10.05 = 10.03
    r_full = am.match_order_book("BUY", 500, order_type="limit", limit_price=10.05, quote=q, ts_code="600519.SH")
    assert r_full["status"] == "FILLED"
    assert r_full["filled_qty"] == 500
    assert r_full["remaining_qty"] == 0
    assert r_full["filled_price"] == 10.03
    assert len(r_full["levels_consumed"]) == 2

    # 深度不足 → PARTIAL + 精确 remaining_qty
    r_part = am.match_order_book("BUY", 700, order_type="limit", limit_price=10.05, quote=q, ts_code="600519.SH")
    assert r_part["status"] == "PARTIAL"
    assert r_part["filled_qty"] == 500
    assert r_part["remaining_qty"] == 200
    assert r_part["filled_price"] == 10.03

    # 卖出降序吃 bids：200@9.98 + 300@9.95 = 9.962 -> 9.96
    r_sell = am.match_order_book("SELL", 500, order_type="limit", limit_price=9.95, quote=q, ts_code="600519.SH")
    assert r_sell["status"] == "FILLED"
    assert r_sell["filled_price"] == 9.96

    # 2% 价格笼子拒单（ask1=10.00 上限 10.20）
    r_cage = am.match_order_book("BUY", 100, order_type="limit", limit_price=10.50, quote=q, ts_code="600519.SH")
    assert r_cage["status"] == "REJECTED" and r_cage["code"] == "PRICE_CAGE_VIOLATION"

    # pending_mode=True 时跳过价格笼子
    r_pend_ok = am.match_order_book(
        "BUY", 100, order_type="limit", limit_price=10.50, quote=q, ts_code="600519.SH", pending_mode=True
    )
    assert r_pend_ok["status"] == "FILLED" and r_pend_ok["filled_price"] == 10.00

    # fresh=False 拦截
    q_stale = dict(q, fresh=False)
    assert am.match_order_book("BUY", 100, order_type="market", quote=q_stale)["status"] == "REJECTED"
    assert am.match_order_book("BUY", 100, order_type="limit", limit_price=10.00, quote=q_stale)["status"] == "PENDING"
    assert am.match_order_book("BUY", 100, order_type="market", quote=q_stale, allow_stale=True)["status"] == "FILLED"

    # 涨停封板：普通下单 REJECTED，挂单复检 pending_mode=True 返回 PENDING
    q_sealed = {"last": 11.0, "fresh": True, "asks": [], "bids": [{"price": 11.0, "vol": 1000}]}
    assert am.match_order_book("BUY", 100, order_type="limit", limit_price=11.0, quote=q_sealed)["status"] == "REJECTED"
    assert am.match_order_book(
        "BUY", 100, order_type="limit", limit_price=11.0, quote=q_sealed, pending_mode=True
    )["status"] == "PENDING"

    # 零股整手截断 vs allow_odd_lot=True
    q_odd = {"last": 10.0, "vol_unit": "shares", "asks": [{"price": 10.0, "vol": 150}]}
    r_no_odd = am.match_order_book("BUY", 150, order_type="limit", limit_price=10.0, quote=q_odd, allow_odd_lot=False)
    assert r_no_odd["status"] == "PARTIAL" and r_no_odd["filled_qty"] == 100 and r_no_odd["remaining_qty"] == 50
    r_odd = am.match_order_book("BUY", 150, order_type="limit", limit_price=10.0, quote=q_odd, allow_odd_lot=True)
    assert r_odd["status"] == "FILLED" and r_odd["filled_qty"] == 150

    # 无显式档位安全退回 last
    r_min = am.match_order_book("BUY", 100, order_type="limit", limit_price=10.0, quote={"last": 10.0})
    assert r_min["status"] == "FILLED" and r_min["filled_price"] == 10.0


# ============================================================ 6. 历史 Bar 撮合与开盘集合竞价


def test_bar_volume_shares_priority_and_explicit_zero() -> None:
    assert am.bar_volume_shares({"volume_shares": 500, "vol_lots": 10, "volume": 99}) == (500.0, True)
    assert am.bar_volume_shares({"vol_lots": 10, "volume": 99}) == (1000.0, True)
    assert am.bar_volume_shares({"volume": 200}, default_volume_unit="shares") == (200.0, True)
    assert am.bar_volume_shares({"volume": 2}, default_volume_unit="hands") == (200.0, True)
    assert am.bar_volume_shares({"vol": 0}) == (0.0, True)
    assert am.bar_volume_shares({"vol_lots": 0.0, "volume": 2000}) == (2000.0, True)
    assert am.bar_volume_shares({"vol_lots": 0.0, "volume": 0.0}) == (0.0, True)
    assert am.bar_volume_shares({"open": 10.0, "close": 10.0}) == (0.0, False)


def test_match_historical_bar_zero_vol_limits_strict_fill_and_vol_cap() -> None:
    # 1. 显式零量拦截（停牌）
    bar_zero = {"open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 0}
    r_zm = am.match_historical_bar("BUY", 100, order_type="market", bar=bar_zero)
    assert r_zm["status"] == "REJECTED" and r_zm["code"] == "SUSPENDED_ZERO_VOLUME"
    r_zl = am.match_historical_bar("BUY", 100, order_type="limit", limit_price=10.0, bar=bar_zero)
    assert r_zl["status"] == "PENDING" and r_zl["code"] == "SUSPENDED_ZERO_VOLUME"

    # 2. 一字涨停拒单 & 整根 Bar 封死涨停排队
    bar_one_up = {"open": 11.0, "high": 11.0, "low": 11.0, "close": 11.0, "volume": 10000}
    r_ow = am.match_historical_bar("BUY", 100, order_type="limit", limit_price=11.0, bar=bar_one_up, limit_up=11.0)
    assert r_ow["status"] == "REJECTED" and r_ow["code"] == "ONE_WORD_LIMIT_UP"

    # 3. strict_limit_fill=True：仅触及 low == limit_price（且 open > limit_price）不成交，必须穿透
    bar_touch = {"open": 10.20, "high": 10.30, "low": 10.00, "close": 10.10, "volume": 10000}
    r_loose = am.match_historical_bar(
        "BUY", 100, order_type="limit", limit_price=10.00, bar=bar_touch, strict_limit_fill=False, slippage_bps=0.0
    )
    assert r_loose["status"] == "FILLED"
    r_strict_no = am.match_historical_bar(
        "BUY", 100, order_type="limit", limit_price=10.00, bar=bar_touch, strict_limit_fill=True, slippage_bps=0.0
    )
    assert r_strict_no["status"] == "PENDING" and r_strict_no["code"] == "LIMIT_NOT_CROSSED"
    r_strict_yes = am.match_historical_bar(
        "BUY", 100, order_type="limit", limit_price=10.01, bar=bar_touch, strict_limit_fill=True, slippage_bps=0.0
    )
    assert r_strict_yes["status"] == "FILLED"

    # 卖出对称 strict_limit_fill=True
    r_sell_no = am.match_historical_bar(
        "SELL", 100, order_type="limit", limit_price=10.30, bar=bar_touch, strict_limit_fill=True, slippage_bps=0.0
    )
    assert r_sell_no["status"] == "PENDING"
    r_sell_yes = am.match_historical_bar(
        "SELL", 100, order_type="limit", limit_price=10.29, bar=bar_touch, strict_limit_fill=True, slippage_bps=0.0
    )
    assert r_sell_yes["status"] == "FILLED"

    # 4. 成交量占比上限：PARTIAL 与 VOLUME_CAP_ZERO
    bar_thin = {"open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0, "volume": 800}  # 25% = 200 股
    r_part = am.match_historical_bar("BUY", 500, order_type="market", bar=bar_thin, max_vol_ratio=0.25)
    assert r_part["status"] == "PARTIAL" and r_part["filled_qty"] == 200 and r_part["remaining_qty"] == 300

    bar_tiny = {"open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0, "volume": 200}  # 25% = 50 股 < 100
    r_zero_cap = am.match_historical_bar("BUY", 100, order_type="market", bar=bar_tiny, max_vol_ratio=0.25)
    assert r_zero_cap["status"] == "PENDING" and r_zero_cap["code"] == "VOLUME_CAP_ZERO"

    # 5. is_spot=True 涨停封板 + 价格笼子
    bar_spot = {"open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "is_spot": True, "sealed_up": True}
    assert am.match_historical_bar("BUY", 100, order_type="limit", limit_price=10.0, bar=bar_spot)["status"] == "REJECTED"

    bar_spot_cage = {"open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "is_spot": True}
    r_sc = am.match_historical_bar(
        "BUY", 100, order_type="limit", limit_price=10.50, bar=bar_spot_cage, strict_price_cage=True
    )
    assert r_sc["status"] == "REJECTED" and r_sc["code"] == "PRICE_CAGE_VIOLATION"


def test_match_open_auction() -> None:
    # 买限价 >= 开盘价：按统一开盘价成交
    r_b_ok = am.match_open_auction("BUY", 200, order_type="limit", limit_price=10.50, open_price=10.20, ts_code="600519.SH")
    assert r_b_ok["status"] == "FILLED" and r_b_ok["filled_price"] == 10.20 and r_b_ok["filled_qty"] == 200

    # 买限价 < 开盘价：不成交转入连续竞价排队
    r_b_miss = am.match_open_auction("BUY", 200, order_type="limit", limit_price=10.10, open_price=10.20, ts_code="600519.SH")
    assert r_b_miss["status"] == "PENDING" and r_b_miss["code"] == "AUCTION_NOT_CROSSED"

    # 卖限价 <= 开盘价：按统一开盘价成交；> 开盘价：排队
    r_s_ok = am.match_open_auction("SELL", 200, order_type="limit", limit_price=10.00, open_price=10.20, ts_code="600519.SH")
    assert r_s_ok["status"] == "FILLED" and r_s_ok["filled_price"] == 10.20
    r_s_miss = am.match_open_auction("SELL", 200, order_type="limit", limit_price=10.30, open_price=10.20, ts_code="600519.SH")
    assert r_s_miss["status"] == "PENDING"

    # 开盘封涨停 / 封跌停
    assert am.match_open_auction("BUY", 100, order_type="limit", limit_price=11.0, open_price=11.0, sealed_up=True)["status"] == "PENDING"
    assert am.match_open_auction("BUY", 100, order_type="market", open_price=11.0, sealed_up=True)["status"] == "REJECTED"
    assert am.match_open_auction("SELL", 100, order_type="limit", limit_price=9.0, open_price=9.0, sealed_down=True)["status"] == "PENDING"

    # 无效开盘价
    assert am.match_open_auction("BUY", 100, order_type="limit", limit_price=10.0, open_price=0.0)["code"] == "NO_OPEN_PRICE"
