"""K 线与 F10 优化及边界修复回归测试。"""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

from app.plugins.kline import f10, root_routes


def test_f10_yoy_handles_negative_base_turnaround() -> None:
    """亏损转盈利/减亏时同比必须用 abs(prev) 作分母，避免符号翻转。"""
    t0 = SimpleNamespace(rows=[{"nyear": "2025"}])
    t2 = SimpleNamespace(rows=[
        {"T002": "2023", "T012": "10000", "T018": "-10000"},
        {"T002": "2024", "T012": "12000", "T018": "5000"},
    ])
    resp = SimpleNamespace(result_sets=[t0, SimpleNamespace(rows=[]), t2])
    parsed = f10._f10_parse_perf(resp)
    assert parsed is not None
    # (-10000 -> +5000): (+15000 / 10000) * 100 = +150.0%
    assert parsed["yoy_net"][1] == 150.0
    assert parsed["yoy_rev"][1] == 20.0


def test_f10_brief_single_profit_forecast_and_mem_first() -> None:
    f10.reset()
    calls: list[tuple[str, tuple]] = []

    class _FakeQ:
        def f10_call(self, fn_name: str, *args, **kwargs):
            calls.append((fn_name, args))
            if fn_name == "valuation":
                return SimpleNamespace(result_sets=[
                    SimpleNamespace(rows=[]),
                    SimpleNamespace(rows=[{"PETTM": "15.2"}]),
                ])
            if fn_name == "profit_forecast":
                return SimpleNamespace(result_sets=[
                    SimpleNamespace(rows=[{"nyear": "2025"}]),
                    SimpleNamespace(rows=[]),
                    SimpleNamespace(rows=[{"T002": "2024", "T012": "10000", "T018": "1000"}]),
                ])
            return SimpleNamespace(result_sets=[], rows=[])

    disk_reads = {"n": 0}

    class _Ctx:
        quotes = _FakeQ()

        def cache_read(self, _name: str):
            disk_reads["n"] += 1
            raise FileNotFoundError

        def cache_write(self, _name: str, _doc):
            pass

    ctx = _Ctx()
    out1 = f10.f10_brief(ctx, "600519.SH")
    assert out1["val"]["pe_ttm"] == 15.2
    # profit_forecast 只应调 1 次（不再为 perf 重复发第二遍 RPC）
    assert [c[0] for c in calls].count("profit_forecast") == 1

    # 第二次命中内存缓存，不再触发 cache_read
    disk_before = disk_reads["n"]
    out2 = f10.f10_brief(ctx, "600519.SH")
    assert out2["val"]["pe_ttm"] == 15.2
    assert disk_reads["n"] == disk_before


def test_build_kline_bg_uses_stock_names_and_null_sw_level_safe(tmp_path) -> None:
    amv_db = tmp_path / "amv.db"
    ths_db = tmp_path / "ths.db"
    c1 = sqlite3.connect(amv_db)
    c1.execute("CREATE TABLE stock_amv (date TEXT, stock TEXT, amv REAL)")
    c1.execute("INSERT INTO stock_amv VALUES ('2026-11-01', '600519', 1e9)")
    # 不建 stock_top：验证读了 stock_names 后不再依赖 700 万行 stock_top
    c1.commit()
    c1.close()

    c2 = sqlite3.connect(ths_db)
    c2.execute("CREATE TABLE broad_index (code TEXT)")
    c2.execute("CREATE TABLE board (code TEXT, name TEXT, sw_level INTEGER)")
    c2.execute("INSERT INTO board VALUES ('885001.TI', '概念无级', NULL)")
    c2.commit()
    c2.close()

    class _Ctx:
        def json_read(self, name: str):
            assert name == "stock_names"
            return {"names": {"600519": "贵州茅台"}}

        def db_read(self, name: str):
            p = amv_db if name == "amv_board.db" else ths_db
            conn = sqlite3.connect(p)
            conn.row_factory = sqlite3.Row
            return conn

        def lib(self, _name: str):
            return SimpleNamespace(stock_state_series=lambda vals: ["S4" for _ in vals])

    ctx = _Ctx()
    bg_stock = root_routes.build_kline_bg(ctx, "600519.SH", mode="stock")
    assert bg_stock["name"] == "贵州茅台"

    bg_null_lvl = root_routes.build_kline_bg(ctx, "885001.TI", mode="l2")
    assert not bg_null_lvl["code"] and "无层级" in bg_null_lvl["reason"]
