# -*- coding: utf-8 -*-
"""kline 插件知行主力持仓（/api/p/kline/tianyan/{ts_code}）零网络后端单测。"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import sim_clock  # noqa: E402
from app.plugins.kline import backend  # noqa: E402


class _FakeQuotes:
    def __init__(self, mf_records: List[Any] | None = None) -> None:
        self.mf_records = list(mf_records or [])
        self.calls: List[tuple] = []

    def normalize(self, code: str) -> str | None:
        s = str(code or "").strip().upper()
        if "." in s:
            body, sfx = s.split(".", 1)
            if len(body) == 6 and body.isdigit() and sfx in ("SH", "SZ", "BJ"):
                return sfx.lower() + body
        return None

    def call(self, fn: str, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((fn, args, kwargs))
        if fn == "money_flow.daily":
            return SimpleNamespace(records=self.mf_records)
        return None


class _FakeTianyanLib:
    DEFAULT_PURPLE_WINDOW = 60

    def __init__(self, dates: List[str], vals: List[float | None], ratios: List[float | None]) -> None:
        self.dates = list(dates)
        self.vals = list(vals)
        self.ratios = list(ratios)
        self.invocations: List[Dict[str, Any]] = []

    def build_main_position(self, ts_code: str, **kwargs: Any) -> Dict[str, Any]:
        self.invocations.append({"ts_code": ts_code, **kwargs})
        intra_fn = kwargs.get("fetch_intraday_fn")
        intra = intra_fn("sh", ts_code[:6]) if (kwargs.get("include_intraday") and callable(intra_fn)) else []
        dates = list(self.dates)
        vals = list(self.vals)
        ratios = list(self.ratios)
        patched = False
        intra_dates: List[str] = []
        for rec in intra:
            d = str(getattr(rec, "date_raw", ""))
            if d and d not in dates:
                dates.append(d)
                vals.append(0.45678)
                ratios.append(0.0123456)
                patched = True
                intra_dates.append(d)
        return {
            "code": ts_code,
            "dates": dates,
            "values": vals,
            "daily_ratio": ratios,
            "window": 60,
            "variant": "orig",
            "cah_source": "cache",
            "intraday_patched": patched,
            "intraday_dates": intra_dates,
            "asof_date": dates[-1] if dates else None,
        }


class _FakeCtx:
    def __init__(self, quotes: Any, lib: Any, sim: Any = None) -> None:
        self.quotes = quotes
        self._lib = lib
        self.sim = sim

    def lib(self, name: str) -> Any:
        if name == "zhixing_tianyan":
            return self._lib
        raise KeyError(name)


def test_tianyan_endpoint_sh_stock_and_intraday_splice():
    q = _FakeQuotes(mf_records=[SimpleNamespace(date_raw=20261215)])
    lib = _FakeTianyanLib(["20261211", "20261214"], [0.12345, 0.23456], [0.01, -0.005])
    ctx = _FakeCtx(q, lib)
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/kline")
    client = TestClient(app)

    r = client.get("/api/p/kline/tianyan/600309.SH")
    assert r.status_code == 200
    d = r.json()
    assert d["code"] == "600309.SH"
    assert d["available"] is True
    assert d["dates"] == ["20261211", "20261214", "20261215"]
    assert d["values"][-1] == 0.4568
    assert d["intraday_patched"] is True
    assert d["intraday_dates"] == ["20261215"]
    assert len(lib.invocations) == 1

    # Second call hits memo cache (no second lib call)
    r2 = client.get("/api/p/kline/tianyan/600309.SH")
    assert r2.status_code == 200
    assert len(lib.invocations) == 1


def test_tianyan_rejects_bj_index_ti_global_without_calling_lib():
    q = _FakeQuotes()
    lib = _FakeTianyanLib(["20261214"], [0.1], [0.01])
    ctx = _FakeCtx(q, lib)
    for bad in ("430047.BJ", "000001.SH", "399006.SZ", "886108.TI", "^GSPC"):
        out = backend.build_tianyan(ctx, bad)
        assert out["available"] is False
        assert out["reason"] == "unsupported"
    assert len(lib.invocations) == 0


def test_tianyan_replay_mode_blocks_intraday_and_truncates_future():
    q = _FakeQuotes(mf_records=[SimpleNamespace(date_raw=20261215)])
    lib = _FakeTianyanLib(["20261210", "20261211", "20261214"], [0.1, 0.2, 0.9], [0.01, 0.02, 0.09])

    class _FakeSim:
        def is_replay(self) -> bool:
            return True

        def current(self) -> Any:
            return SimpleNamespace(daily_watermark="20261211", as_of_date="20261211", reveal=False)

        def cache_scope(self, g: str = "daily") -> str:
            return "replay:d:20261211"

    ctx = _FakeCtx(q, lib, sim=_FakeSim())
    out = backend.build_tianyan(ctx, "600309.SH")
    assert out["available"] is True
    assert out["dates"] == ["20261210", "20261211"]
    assert out["values"] == [0.1, 0.2]
    assert out["asof_date"] == "20261211"
    assert out["intraday_patched"] is False
    assert lib.invocations[0]["include_intraday"] is False
    assert len(q.calls) == 0
    assert sim_clock is not None


def _make_cah_bytes(n_days: int, start_ymd: int = 20260101, buy_slot: int = 1200, sell_slot: int = 1000) -> bytes:
    """构造 n_days 条合法 88B .cah 字节（每日净流比 = 4*(buy_slot - sell_slot)/50000）。"""
    import struct
    from datetime import date, timedelta

    d0 = date(start_ymd // 10000, (start_ymd // 100) % 100, start_ymd % 100)
    chunks: List[bytes] = []
    cur = d0
    for _ in range(n_days):
        while cur.weekday() >= 5:
            cur += timedelta(days=1)
        ymd = int(cur.strftime("%Y%m%d"))
        buf = bytearray(88)
        struct.pack_into("<Iff", buf, 0, ymd, 10000.0, 1e8)
        # 4 rows x (buy=1000, sell=1000, active_buy=buy_slot, active_sell=sell_slot)
        B = [1000, 1000, buy_slot, sell_slot] * 4
        struct.pack_into("<16H", buf, 0x2C, *B)
        chunks.append(bytes(buf))
        cur += timedelta(days=1)
    return b"".join(chunks)


def test_portable_zhixing_tianyan_exports_and_import_hygiene():
    from app.core import arch_guard, paths
    from app.lib import zhixing_tianyan as zt

    lib_file = ROOT / "app" / "lib" / "zhixing_tianyan.py"
    assert lib_file.is_file()
    assert arch_guard.find_forbidden_lib_usage(lib_file.read_text(encoding="utf-8")) == []
    spec = paths.READABLE_LIB["zhixing_tianyan"]
    for name in spec.exports:
        assert hasattr(zt, name), f"missing export: {name}"


def test_portable_zhixing_tianyan_local_cah_and_intraday_splice(tmp_path, monkeypatch):
    from app.lib import zhixing_tianyan as zt

    cah_dir = tmp_path / "l2_cah"
    cah_dir.mkdir(parents=True)
    (cah_dir / "sh600309.cah").write_bytes(_make_cah_bytes(65, start_ymd=20260105, buy_slot=1250, sell_slot=1000))
    monkeypatch.setenv("PANEL_V2_CAH_DIR", str(cah_dir))
    monkeypatch.delenv("TDX_HOME", raising=False)
    monkeypatch.delenv("PANEL_V2_L2_CRED_FILE", raising=False)

    # 每日净流比 = 4 * 250 / 50000 = 0.02；60 日窗口和 = 1.20
    intra_rec = {
        "date_raw": 20261215,
        "total_amount": 2e8,
        "buckets": [1000, 1000, 1500, 1000] * 4,
    }
    res = zt.build_main_position(
        "600309.SH",
        include_intraday=True,
        fetch_intraday_fn=lambda m, c: [intra_rec],
    )
    assert res["cah_source"] == "cache"
    assert res["intraday_patched"] is True
    assert res["intraday_dates"] == ["20261215"]
    assert len(res["dates"]) == 66
    assert abs(res["values"][59] - 1.20) < 1e-6
    assert abs(res["values"][-1] - (59 * 0.02 + 0.04)) < 1e-6


def test_portable_zhixing_tianyan_tdx_home_offline_cah(tmp_path, monkeypatch):
    from app.lib import zhixing_tianyan as zt

    empty_cache = tmp_path / "empty_cache"
    tdx_eday = tmp_path / "tdx" / "vipdoc" / "sz" / "eday"
    tdx_eday.mkdir(parents=True)
    (tdx_eday / "sz000001.cah").write_bytes(_make_cah_bytes(62, start_ymd=20260105, buy_slot=1100, sell_slot=1000))
    monkeypatch.setenv("PANEL_V2_CAH_DIR", str(empty_cache))
    monkeypatch.setenv("TDX_HOME", str(tmp_path / "tdx"))
    monkeypatch.delenv("PANEL_V2_L2_CRED_FILE", raising=False)

    res = zt.build_main_position("000001.SZ", include_intraday=False)
    assert res["cah_source"] == "tdx_local"
    assert len(res["dates"]) == 62
    assert res["values"][-1] is not None
    assert abs(res["values"][-1] - 60 * (4 * 100 / 50000.0)) < 1e-6


def test_portable_zhixing_tianyan_missing_cah_and_cred_graceful(tmp_path, monkeypatch):
    from app.lib import zhixing_tianyan as zt

    monkeypatch.setenv("PANEL_V2_CAH_DIR", str(tmp_path / "no_cah"))
    monkeypatch.setenv("PANEL_V2_DATA_DIR", str(tmp_path / "no_data"))
    monkeypatch.delenv("TDX_HOME", raising=False)
    monkeypatch.delenv("PANEL_V2_L2_CRED_FILE", raising=False)

    ctx = _FakeCtx(_FakeQuotes(), zt)
    out = backend.build_tianyan(ctx, "600309.SH")
    assert out["available"] is False
    assert out["cah_source"] == "none"
    assert out["values"] == []
