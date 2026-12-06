# -*- coding: utf-8 -*-
"""因子健康门禁 + 状态灯（2026-12-07）。

背景：盘后对账（夏天-activity/工具/track_factor_reconcile.py）把每票「本地 vs eltdx
前复权价」的比对结果写进 track_pool.db::factor_health。面板据此做两件事：

  1. **门禁**：状态不是 ok/auto_healed 的票，本地日线一律不用 → 回退 eltdx。
     即使盘后链完全漏检，看盘时也不会看到错价；
  2. **状态灯**：/api/health/factor 给顶栏用，绿/黄/红三级 + 未解释差异清单。

本文件只守这两件事的口径，不碰取数链本身（那在 test_kline_local_daily.py）。
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from app.plugins.kline import root_routes as rr  # noqa: E402


class _Bar:
    def __init__(self, day: str, close: float):
        self.time = datetime.strptime(day + "1500", "%Y%m%d%H%M")
        self.open = self.high = self.low = self.close = close
        self.volume_lots = 100.0
        self.amount = 1e6


class _Page:
    def __init__(self, bars):
        self.bars = list(bars)


class _Quotes:
    def __init__(self, daily=None):
        self.daily = daily or []
        self.calls = []

    def normalize(self, code):
        return str(code)

    def call(self, fn_name, *args, **kwargs):
        self.calls.append((fn_name, kwargs.get("period")))
        if fn_name == "bars.get":
            return _Page(self.daily)
        return None


class _Clock:
    def __init__(self, day8):
        self.day8 = day8

    def expected_data_date8(self):
        return self.day8


class _Ctx:
    def __init__(self, db_path, expected="20261203", quotes=None):
        self._db = db_path
        self.trade_clock = _Clock(expected)
        self.quotes = quotes or _Quotes()

    def db_read(self, name):
        if name != rr.LOCAL_DAILY_DB:
            raise FileNotFoundError(name)
        con = sqlite3.connect("file:%s?mode=ro" % str(self._db).replace("\\", "/"), uri=True)
        return con

    def lib(self, name):
        raise FileNotFoundError(name)


def _mk_db(tmp_path: Path, health=None, with_health_table=True):
    p = tmp_path / "track_pool.db"
    con = sqlite3.connect(str(p))
    con.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL,"
                " low REAL, close REAL, vol REAL, amount REAL, PRIMARY KEY (ts_code, trade_date))")
    con.execute("CREATE TABLE factor (ts_code TEXT, trade_date TEXT, qfq_scale REAL,"
                " qfq_offset REAL, PRIMARY KEY (ts_code, trade_date))")
    con.executemany("INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)", [
        ("000001.SZ", "20261201", 10.0, 10.2, 9.7, 10.1, 1000.0, 1e6),
        ("000001.SZ", "20261202", 10.5, 10.7, 10.2, 10.6, 1100.0, 1.1e6),
    ])
    if with_health_table:
        con.execute("CREATE TABLE factor_health (ts_code TEXT PRIMARY KEY, status TEXT,"
                    " anchor_date TEXT, local_close REAL, remote_close REAL, diff REAL,"
                    " checked_at TEXT, detail TEXT)")
        for h in health or []:
            con.execute("INSERT INTO factor_health VALUES (?,?,?,?,?,?,?,?)", h)
    con.commit()
    con.close()
    return p


@pytest.fixture()
def local_on(monkeypatch):
    monkeypatch.setattr(rr, "LOCAL_DAILY_ON", True)
    return True


def _h(code, status, diff=0.0, checked="20261206 23:50:00"):
    return (code, status, "20251209", 10.0, 10.0 + diff, diff, checked, "")


# ---------------- 门禁 ----------------

def test_bad_ticket_falls_back_to_eltdx(tmp_path, local_on):
    db = _mk_db(tmp_path, health=[_h("000001.SZ", "known_diff", 0.5)])
    ctx = _Ctx(db)
    assert rr._local_daily_bars(ctx, "000001.SZ", 10) is None, "对账判过不一致的票必须回退 eltdx"
    # 同库里另一只没问题的票照常走本地
    con = sqlite3.connect(str(db))
    con.execute("INSERT INTO kline VALUES ('600519.SH','20261201',10,10,10,10,100,1e6)")
    con.commit()
    con.close()
    assert rr._local_daily_bars(ctx, "600519.SH", 10)


def test_health_table_missing_does_not_block(tmp_path, local_on):
    """对账没跑过（无 factor_health 表）→ 不拦本地取数。"""
    db = _mk_db(tmp_path, with_health_table=False)
    assert rr._factor_health_bad(_Ctx(db)) == set()
    assert rr._local_daily_bars(_Ctx(db), "000001.SZ", 10)


def test_index_code_never_uses_local(tmp_path, local_on):
    """指数不走本地（6 位撞码 + 本地序列与 eltdx 有差）。"""
    db = _mk_db(tmp_path)
    con = sqlite3.connect(str(db))
    con.execute("INSERT INTO kline VALUES ('000001.SH','20261201',3800,3800,3800,3800,1e8,1e6)")
    con.commit()
    con.close()
    assert rr._local_daily_bars(_Ctx(db), "000001.SH", 10) is None
    assert rr._is_index_like("399001.SZ") and not rr._is_index_like("000001.SZ")


# ---------------- 状态灯 ----------------

def test_lamp_green(tmp_path, local_on):
    db = _mk_db(tmp_path, health=[_h("000001.SZ", "ok"), _h("600519.SH", "ok")])
    out = rr.build_factor_health(_Ctx(db))
    assert out["ok"] is True and out["lamp"] == "green"
    assert out["total"] == 2 and out["unexplained_count"] == 0
    assert out["mode"] == "LOCAL"


def test_lamp_yellow_on_small_unexplained(tmp_path, local_on):
    db = _mk_db(tmp_path, health=[_h("000001.SZ", "ok"), _h("600519.SH", "known_diff", 0.3)])
    out = rr.build_factor_health(_Ctx(db))
    assert out["lamp"] == "yellow" and out["unexplained_count"] == 1
    assert out["unexplained"][0]["ts_code"] == "600519.SH"


def test_lamp_green_even_with_auto_healed(tmp_path, local_on):
    """自愈是正常工作，不染黄（否则天天黄灯 = 没灯）；自愈数写在文字/悬停里。"""
    db = _mk_db(tmp_path, health=[_h("000001.SZ", "auto_healed")])
    out = rr.build_factor_health(_Ctx(db))
    assert out["lamp"] == "green" and out["healed"] == 1


def test_lamp_red_on_many_or_mismatch(tmp_path, local_on):
    many = [_h("0000%02d.SZ" % i, "known_diff", 0.1)
            for i in range(rr.FACTOR_HEALTH_UNEXPLAINED_MAX + 1)]
    out = rr.build_factor_health(_Ctx(_mk_db(_mk(tmp_path, "a"), health=many)))
    assert out["lamp"] == "red"
    one = [_h("000001.SZ", "mismatch", 0.2)]
    out2 = rr.build_factor_health(_Ctx(_mk_db(_mk(tmp_path, "b"), health=one)))
    assert out2["lamp"] == "red"


def test_health_unreadable(tmp_path):
    ctx = _Ctx(tmp_path / "nope.db")
    out = rr.build_factor_health(ctx)
    assert out["ok"] is False and out["lamp"] == "unknown"


def _mk(tmp_path, name):
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def test_health_endpoint_registered():
    class _Ctx2:
        def db_read(self, name):
            raise FileNotFoundError(name)

    router = rr.register_root(_Ctx2())
    assert "/health/factor" in {r.path for r in router.routes}
