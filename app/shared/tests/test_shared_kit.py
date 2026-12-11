# -*- coding: utf-8 -*-
"""app/shared 共享工具层单元测试。"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.shared.codes import digits6, suffix_of
from app.shared.holdings import (
    label_stale,
    paper_holdings_view,
    prev_close,
    quotes_for,
    resolve_holdings,
    stop_distance_state,
    trade_mode,
    worst_severity,
)
from app.shared.live_overlay import (
    aggregate_board_pct,
    build_quote_index,
    get_live_snapshot,
    load_l2_track_live_pct,
    lookup_quote,
    should_overlay,
)
from app.shared.panel_io import (
    db_conn_503,
    db_conn_opt,
    db_rows_safe,
    name_index,
    name_of,
    read_panel,
    read_panel_or_404,
    read_state,
)
from app.shared.plugin_kit import CtxBinder, TTLCache, load_sibling_module
from app.shared.values import as_float, fmt_num, is_finite, is_postclose, parse_ts, pct_rank_half_tie


def test_values_helpers() -> None:
    assert is_finite(1.5)
    assert is_finite("3.14")
    assert not is_finite(None)
    assert not is_finite(float("nan"))
    assert not is_finite(float("inf"))

    assert as_float("") is None
    assert as_float("nan") is None
    assert as_float("2.5") == 2.5

    assert fmt_num(None) == "—"
    assert fmt_num(1.236, 2) == "1.24"

    assert parse_ts("2026-12-07 09:30:00") == datetime(2026, 12, 7, 9, 30, 0)
    assert parse_ts("bad") is None

    assert pct_rank_half_tie([1, 2, 3, 4, 5], 3) == pytest.approx(0.5)
    assert pct_rank_half_tie([1, 2, 3], 2) is None

    class _Clock:
        def postclose(self) -> bool:
            return True

    class _Ctx:
        trade_clock = _Clock()

    assert is_postclose(_Ctx()) is True
    assert is_postclose(object()) is False


def test_codes_helpers() -> None:
    assert digits6("881166.TI") == "881166"
    assert digits6("abc") == "abc"
    assert suffix_of("920087") == "BJ"
    assert suffix_of("600519") == "SH"
    assert suffix_of("000001") == "SZ"
    assert suffix_of("881101") == "SH"
    assert suffix_of("12345") is None


def test_plugin_kit_cache_and_binder(tmp_path: Path) -> None:
    cache = TTLCache(max_size=2)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.set("c", 3)
    assert cache.get("a", 10.0) is None
    assert cache.get("b", 10.0) == 2
    time.sleep(0.02)
    assert cache.get("b", 0.001) is None

    binder = CtxBinder("test_shared_ctx")
    binder.bind("ctx1")
    assert binder.active() == "ctx1"
    assert binder.active("ctx2") == "ctx2"

    mod_file = tmp_path / "sib_mod.py"
    anchor = tmp_path / "anchor.py"
    mod_file.write_text("VALUE = 42\n", encoding="utf-8")
    anchor.write_text("", encoding="utf-8")
    loaded = load_sibling_module(anchor, "", "test_shared_tmp", "sib_mod")
    assert loaded.VALUE == 42


def test_panel_io_and_holdings() -> None:
    class _FakeCtx:
        def __init__(self) -> None:
            self.panels = {
                "real_positions": {
                    "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "positions": [{"code": "600519.SH", "qty": 100, "cost_price": 1500.0}],
                },
                "watchlist_quotes": {
                    "asof": "2026-12-07 14:55:00",
                    "quotes": {"600519.SH": {"price": 1530.0, "change_pct": 2.0}},
                },
            }

        def panel_json(self, name: str):
            if name not in self.panels:
                raise FileNotFoundError(name)
            return self.panels[name]

        def state_json(self, name: str):
            return {"trade_mode": "live"} if name == "engine_state" else {}

        def json_read(self, name: str):
            return {"names": {"600519": "贵州茅台"}} if name == "stock_names" else {}

    ctx = _FakeCtx()
    assert read_panel(ctx, "missing") is None
    with pytest.raises(HTTPException) as exc_info:
        read_panel_or_404(ctx, "missing")
    assert exc_info.value.status_code == 404
    assert read_state(ctx, "engine_state") == {"trade_mode": "live"}
    names = name_index(ctx)
    assert name_of(None, "600519.SH", names) == "贵州茅台"

    assert worst_severity(["GREEN", "RED", "YELLOW"]) == "RED"
    assert prev_close({"price": 11.0, "change_pct": 10.0}) == 10.0
    assert stop_distance_state(10.3, 10.0) == "RED"
    assert stop_distance_state(10.8, 10.0) == "YELLOW"
    assert stop_distance_state(11.5, 10.0) == "GREEN"

    q = quotes_for(ctx, ["600519.SH"])
    assert q["600519.SH"]["price"] == 1530.0
    assert trade_mode(ctx) == "live"
    res = resolve_holdings(ctx, {"updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "holdings": []})
    assert res["source"] == "real_positions.json"
    assert res["items"][0]["name"] == "贵州茅台"
    assert res["stale"]["state"] == "empty"

    old = (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
    assert label_stale({"updated_at": old, "holdings": [{"ts_code": "600519.SH"}]})["state"] == "stale"

    with db_conn_opt(ctx, "any.db") as conn:
        assert conn is None
    with pytest.raises(HTTPException):
        with db_conn_503(ctx, "any.db"):
            pass
    assert db_rows_safe(object(), "SELECT 1") == []
    assert paper_holdings_view(ctx, None)["source_missing"] is True


def test_live_overlay_helpers_and_collision_guard() -> None:
    # 1. build_quote_index & lookup_quote（含 000001.SH vs 000001.SZ 防串台）
    qmap = {
        "000001.SH": {"code": "000001.SH", "price": 3650.0, "pct": 0.5},
        "000001.SZ": {"code": "000001.SZ", "price": 12.1, "pct": 1.2},
        "600519.SH": {"code": "600519.SH", "price": 1500.0, "pct": 2.0},
    }
    idx = build_quote_index(qmap)
    assert lookup_quote(idx, "000001.SH")["price"] == 3650.0
    assert lookup_quote(idx, "sh000001")["price"] == 3650.0
    assert lookup_quote(idx, "000001.SZ")["price"] == 12.1
    assert lookup_quote(idx, "sz000001")["price"] == 12.1
    assert lookup_quote(idx, "000001")["price"] == 12.1  # 裸 6 位归属平安银行（SZ），绝不串到上证指数
    assert lookup_quote(idx, "sh600519")["price"] == 1500.0
    assert lookup_quote(idx, "600519")["price"] == 1500.0
    # 显式后缀不跨市误命中
    assert lookup_quote({"000001.SZ": qmap["000001.SZ"], "000001": qmap["000001.SZ"]}, "000001.SH") is None

    # 2. should_overlay & get_live_snapshot（安全委派 + 极简 mock 兜底）
    class _MockCtx:
        class trade_clock:
            @staticmethod
            def should_overlay_live(d, now=None):
                return True, "post_close_transition"

        class quotes:
            @staticmethod
            def live_snapshot(codes=None, **kwargs):
                return {"trade_date": "20261210", "count": 1, "quotes": {"600519.SH": qmap["600519.SH"]}}

        @staticmethod
        def panel_json(name: str):
            if name == "amv_live_sector_track":
                return {
                    "dates": {
                        "20261210": [
                            {"ts": "2026-12-10 14:55:00", "boards": {"881101.TI": {"amv_pct": 9.9, "chg_w": 1.1}}},
                            {
                                "ts": "2026-12-10 15:00:02",
                                "boards": {
                                    "881101.TI": {"amv_pct": 8.8, "chg_w": 2.34, "change_pct": 2.0, "chg_e": 1.9},
                                    "881102.TI": {"amv_pct": 7.7, "change_pct": 1.56, "chg_e": 1.2},
                                    "881103.TI": {"amv_pct": 6.6, "chg_e": -0.45},
                                    "881104.TI": {"amv_pct": 5.5},  # 只有 amv_pct：必须跳过！
                                },
                            },
                        ]
                    }
                }
            raise FileNotFoundError(name)

    mctx = _MockCtx()
    assert should_overlay(mctx, "20261209") == (True, "post_close_transition")
    assert should_overlay(object(), "20261210", now=datetime(2026, 12, 10, 15, 30)) == (False, "post_close_solidified")
    snap = get_live_snapshot(mctx)
    assert snap["count"] == 1
    assert get_live_snapshot(object())["quotes"] == {}

    # 3. load_l2_track_live_pct（严禁使用 amv_pct）
    l2 = load_l2_track_live_pct(mctx, "2026-12-10")
    assert l2 == {"881101.TI": 2.34, "881102.TI": 1.56, "881103.TI": -0.45}
    assert "881104.TI" not in l2

    # 4. aggregate_board_pct（ALL / INDEX / L2 / L3-CONCEPT / 空成员不伪造 0）
    index_quotes = {
        "880008.SH": {"code": "880008.SH", "pct": 1.5},
        "000001.SH": {"code": "000001.SH", "pct": 0.49},
    }
    agg = aggregate_board_pct(
        {
            "ALL": [],
            "000001.SH": [],
            "881101.TI": ["600519.SH"],
            "885001.TI": ["000001.SZ", "600519.SH", "missing.SH"],
            "885999.TI": ["missing.SH"],
        },
        idx,
        l2_track_pct=l2,
        index_quotes=index_quotes,
    )
    assert agg["ALL"] == 1.5
    assert agg["000001.SH"] == 0.49
    assert agg["881101.TI"] == 2.34          # L2 优先走轨道
    assert agg["885001.TI"] == 1.6           # (1.2 + 2.0) / 2
    assert "885999.TI" not in agg            # 无有效成分不伪造 0.0


def test_holdings_quotes_for_prefers_live_hub_over_depth() -> None:
    depth_calls = {"n": 0}

    class _HubQuotes:
        def live_quotes_map(self, codes=None, **kwargs):
            return {
                "600519.SH": {
                    "code": "600519.SH",
                    "price": 1525.0,
                    "pre_close": 1500.0,
                    "pct": 1.67,
                    "change_pct": 1.6667,
                    "open": 1505.0,
                    "asof": "2026-12-10 14:30:00",
                    "source": "eltdx:live_hub",
                }
            }

        def depth(self, glb):
            depth_calls["n"] += 1
            return None

    class _Ctx:
        quotes = _HubQuotes()

        def panel_json(self, name: str):
            raise FileNotFoundError(name)

    res = quotes_for(_Ctx(), ["600519.SH", "510300.SH"])
    assert res["600519.SH"]["price"] == 1525.0
    assert res["600519.SH"]["source"] == "eltdx:live_hub"
    assert res["600519"]["prev_close"] == 1500.0
    assert depth_calls["n"] == 0, "有 live_quotes_map 时绝不回退逐只 depth()"
