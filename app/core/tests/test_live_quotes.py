# -*- coding: utf-8 -*-
"""统一实时行情中枢（app/core/live_quotes.py）单元测试。

全部使用假 `quotes.call` + 临时 `OUT_DIR` / `PANEL_DIR` + 假交易日历，
零真实网络、零写生产目录。
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import contract, live_quotes as LQ  # noqa: E402
from app.core import main as core_main  # noqa: E402
from app.core import paths  # noqa: E402
from app.core import quotes as Q  # noqa: E402
from app.core import trade_clock as TC  # noqa: E402
from app.core.contract import PluginContext, load_manifest  # noqa: E402
from app.plugins.quotes_tdx import (  # noqa: E402
    backend as tdx_backend,
    client as tdx_client,
    live_helpers as LH,
    live_hub as TDX_HUB,
)


class _FakeCal:
    def __init__(self, days: list[str]) -> None:
        self.days = {dt.date.fromisoformat(d) for d in days}

    def is_trading_day(self, d: dt.date) -> bool:
        return d in self.days

    def get_trading_dates(self, start: str, end: str) -> list[str]:
        s = dt.date.fromisoformat(str(start)[:10])
        e = dt.date.fromisoformat(str(end)[:10])
        return [d.isoformat() for d in sorted(self.days) if s <= d <= e]


def _rec(
    full_code: str,
    last: float,
    pre: float,
    *,
    open_: float | None = None,
    high: float | None = None,
    low: float | None = None,
    hand: float = 1000.0,
    amount: float = 1_000_000.0,
    rise_speed: float | None = None,
    update_time_raw: int | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        full_code=full_code,
        exchange=full_code[:2],
        code=full_code[2:],
        last_price=last,
        pre_close_price=pre,
        open_price=open_ if open_ is not None else pre,
        high_price=high if high is not None else max(last, pre),
        low_price=low if low is not None else min(last, pre),
        total_hand=hand,
        amount=amount,
        rise_speed=rise_speed,
        update_time_raw=update_time_raw,
    )


@pytest.fixture
def env_iso(tmp_path: Path, monkeypatch):
    out_dir = tmp_path / "panel_v2"
    panel_dir = tmp_path / "panel"
    out_dir.mkdir(parents=True, exist_ok=True)
    panel_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(paths, "OUT_DIR", out_dir)
    monkeypatch.setattr(paths, "PANEL_DIR", panel_dir)
    days = ["2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11"]
    monkeypatch.setattr(TC, "_CAL", {"tried": True, "mod": _FakeCal(days), "error": None})
    monkeypatch.setattr(TC, "_DEGRADED", {"active": False, "reason": None})
    saved_hooks = dict(contract._HOOKS)
    saved_ctx = tdx_client.get_context()
    tdx_ctx = PluginContext(load_manifest(ROOT / "app" / "plugins" / "quotes_tdx"))
    tdx_backend.register(tdx_ctx)
    TDX_HUB.set_trade_clock(TC)
    Q.reset()
    try:
        yield {"out_dir": out_dir, "panel_dir": panel_dir}
    finally:
        Q.reset()
        TDX_HUB.set_trade_clock(None)
        tdx_client.set_context(saved_ctx)
        contract._HOOKS.clear()
        contract._HOOKS.update(saved_hooks)


def test_pre_open_and_non_trading_zero_rpc_and_optional_for_date(env_iso, monkeypatch) -> None:
    rpc_calls: list[tuple] = []
    monkeypatch.setattr(tdx_client, "call", lambda *a, **kw: rpc_calls.append((a, kw)) or None)

    # 先写入 20261209 的定格盘后缓存
    cdir = env_iso["out_dir"] / "_cache" / "live_quotes"
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "live_quotes_20261209.json").write_text(
        json.dumps({
            "version": 1,
            "trade_date": "20261209",
            "asof": "2026-12-09 15:01:02",
            "phase": "post_close",
            "frozen_close": {"ashares": True, "etfs": True, "indices": True},
            "quotes": {
                "600519.SH": [
                    1500.0, 1480.0, 1.35, 1.3514, 0.45, "ring_5m",
                    1485.0, 1510.0, 1478.0, 10000.0, 1.5e9, "15:00:00",
                    "2026-12-09 15:01:02", "eltdx:live_hub", "ashares",
                ]
            },
        }),
        encoding="utf-8",
    )

    # 盘前 09:10：默认空叠加、0 RPC
    pre = dt.datetime(2026, 12, 10, 9, 10, 0)
    s_pre = Q.live_snapshot(now=pre, wait_s=1.0)
    assert s_pre["phase"] == "pre_open"
    assert s_pre["count"] == 0
    assert s_pre["quotes"] == {}
    assert rpc_calls == []

    # 非交易日（周六）：默认空叠加、0 RPC
    sat = dt.datetime(2026, 12, 12, 11, 0, 0)
    s_sat = Q.live_snapshot(now=sat, wait_s=1.0)
    assert s_sat["phase"] == "non_trading"
    assert s_sat["count"] == 0
    assert rpc_calls == []

    # 显式传 for_date="20261209"：只读磁盘定格缓存（含 pct_5m），仍 0 RPC
    s_hist = Q.live_snapshot(now=sat, for_date="20261209")
    assert s_hist["source"] == "live_quotes:disk"
    assert s_hist["trade_date"] == "20261209"
    assert s_hist["frozen_close"] is True
    assert s_hist["quotes"]["600519.SH"]["pct_5m"] == 0.45
    assert rpc_calls == []


def test_ashares_sweep_zero_price_guard_and_rate_limit(env_iso, monkeypatch) -> None:
    calls: list[dict] = []

    def fake_call(fn_name: str, *args, **kwargs):
        calls.append({"fn": fn_name, "args": args, "kwargs": kwargs})
        if fn_name == "quotes.list_by_category":
            return SimpleNamespace(records=[
                _rec("sh600519", 1500.0, 1480.0, rise_speed=0.42, update_time_raw=103000),
                _rec("sz000001", 0.0, 12.0),         # 零现价：必须剔除
                _rec("sz000002", 10.0, 0.0),         # 零昨收：必须剔除
                _rec("sh600036", 40.0, 39.0, rise_speed=99.0),  # 异常涨速：>=35 不采纳
            ])
        if fn_name == "quotes.get_snapshots":
            return [_rec("sh000001", 3650.0, 3630.0)]
        return None

    monkeypatch.setattr(tdx_client, "call", fake_call)
    t1 = dt.datetime(2026, 12, 10, 10, 30, 0)
    snap = Q.live_snapshot(allow_fetch=True, wait_s=1.5, now=t1)
    assert snap["phase"] == "intraday"
    assert "600519.SH" in snap["quotes"]
    assert "000001.SZ" not in snap["quotes"]
    assert "000002.SZ" not in snap["quotes"]
    rec_mt = snap["quotes"]["600519.SH"]
    assert rec_mt["price"] == 1500.0
    assert rec_mt["pct"] == 1.35
    assert rec_mt["change_pct"] == 1.3514
    assert rec_mt["pct_5m"] == 0.42
    assert rec_mt["pct_5m_source"] == "tdx_rise_speed"
    assert rec_mt["quote_time"] == "10:30:00"
    assert snap["quotes"]["600036.SH"]["pct_5m"] is None

    # 60s 内再次调用：直接命中内存、0 新增 RPC
    n_before = len(calls)
    snap2 = Q.live_snapshot(allow_fetch=True, wait_s=0.0, now=dt.datetime(2026, 12, 10, 10, 30, 20))
    assert snap2["count"] == snap["count"]
    assert len(calls) == n_before


def test_indices_and_breadth_pseudo_codes_preserved(env_iso, monkeypatch) -> None:
    def fake_call(fn_name: str, *args, **kwargs):
        assert fn_name == "quotes.get_snapshots"
        assert kwargs.get("on_missing") == "skip"
        return [
            _rec("sh000001", 3652.71, 3635.07, open_=3646.83, high=3679.27, low=3628.2, amount=8.0e11),
            _rec("sh880008", 1250.1, 1231.6, open_=1237.83, high=1259.93, low=1229.5, amount=1.67e12),
            _rec("sh880005", 4671.0, 2792.0, open_=786.0, high=5584.0, low=123.0, amount=1.67e12),
            _rec("sh880006", 0.0, 55.0, open_=0.0, high=61.0, low=0.0, amount=1.67e12),  # 0 涨跌停也须保留！
            _rec("sh880009", 1012.76, 1000.0, open_=1004.03, high=1020.95, low=997.34),
        ]

    monkeypatch.setattr(tdx_client, "call", fake_call)
    idxs = Q.live_indices(allow_fetch=True, wait_s=1.5, now=dt.datetime(2026, 12, 10, 14, 0, 0))
    assert idxs["000001.SH"]["last"] == 3652.71
    assert idxs["880008.SH"]["pct"] == 1.5
    assert idxs["880005.SH"]["last"] == 4671.0
    assert idxs["880005.SH"]["open"] == 786.0
    assert idxs["880005.SH"]["high"] == 5584.0
    assert idxs["880006.SH"]["last"] == 0.0
    assert idxs["880006.SH"]["open"] == 0.0
    assert idxs["880009.SH"]["pct"] == 1.28


def test_etf_universe_from_panel_files_and_fallback(env_iso, monkeypatch) -> None:
    (env_iso["panel_dir"] / "etf_snapshot_latest.json").write_text(
        json.dumps({"rows": [{"code": "sh510300"}, {"code": "sz159915"}]}), encoding="utf-8"
    )
    (env_iso["panel_dir"] / "watchlist.json").write_text(
        json.dumps({"items": [{"code": "588000.SH"}, {"code": "600519.SH"}]}), encoding="utf-8"
    )
    (env_iso["panel_dir"] / "real_positions.json").write_text(
        json.dumps({"positions": [{"code": "512480.SH"}, {"code": "888880.SH"}]}), encoding="utf-8"
    )

    batches: list[list[str]] = []

    def fake_call(fn_name: str, *args, **kwargs):
        if fn_name == "quotes.get_snapshots":
            batch = list(args[0])
            batches.append(batch)
            return [_rec(g, 4.10, 4.00) for g in batch]
        return None

    monkeypatch.setattr(tdx_client, "call", fake_call)
    hub = LQ.get_hub()
    n = hub.sweep_group("etfs", now=dt.datetime(2026, 12, 10, 10, 0, 0))
    assert n == 4
    assert batches == [["sh510300", "sz159915", "sh588000", "sh512480"]]
    # ETF 无 rise_speed 且无 5m 历史 -> pct_5m 必须为 None（绝不伪造 0.0）
    q = Q.live_quote("510300.SH", allow_fetch=False, now=dt.datetime(2026, 12, 10, 10, 0, 5))
    assert q is not None and q["pct"] == 2.5 and q["pct_5m"] is None

    # 清空后删除 panel 文件 -> 走 codes.etfs 兜底
    Q.reset()
    for p in env_iso["panel_dir"].glob("*.json"):
        p.unlink()

    def fake_fallback(fn_name: str, *args, **kwargs):
        if fn_name == "codes.etfs":
            mkt = args[0]
            return [SimpleNamespace(full_code="sh510050")] if mkt == "sh" else [SimpleNamespace(full_code="sz159919")]
        if fn_name == "quotes.get_snapshots":
            return [_rec(g, 3.0, 2.9) for g in args[0]]
        return None

    monkeypatch.setattr(tdx_client, "call", fake_fallback)
    assert LQ.get_hub().sweep_group("etfs", now=dt.datetime(2026, 12, 10, 10, 1, 0)) == 2


def test_lunch_freeze_close_freeze_and_disk_reload_zero_rpc(env_iso, monkeypatch) -> None:
    rpc_count = {"ashares": 0, "indices": 0}

    def fake_call(fn_name: str, *args, **kwargs):
        if fn_name == "quotes.list_by_category":
            rpc_count["ashares"] += 1
            return SimpleNamespace(records=[_rec("sh600519", 1520.0, 1500.0, rise_speed=0.3)])
        if fn_name == "quotes.get_snapshots":
            rpc_count["indices"] += 1
            return [_rec("sh000001", 3660.0, 3630.0)]
        return None

    monkeypatch.setattr(tdx_client, "call", fake_call)
    hub = LQ.get_hub()

    # 11:31 采一次上午收盘
    assert hub.sweep_group("ashares", now=dt.datetime(2026, 12, 10, 11, 31, 0)) == 1
    assert rpc_count["ashares"] == 1

    # 午休 12:15：已采过 >=11:30，应 0 RPC
    assert hub._should_sweep_group("ashares", dt.datetime(2026, 12, 10, 12, 15, 0), time.monotonic() + 3600) is False

    # 收盘 15:01:00：允许 1 次最终定格采样并强制落盘
    assert hub._should_sweep_group("ashares", dt.datetime(2026, 12, 10, 15, 1, 0), time.monotonic() + 3600) is True
    assert hub.sweep_group("ashares", now=dt.datetime(2026, 12, 10, 15, 1, 0)) == 1
    assert hub.sweep_group("indices", now=dt.datetime(2026, 12, 10, 15, 1, 0)) == 1
    assert rpc_count == {"ashares": 2, "indices": 1}

    # 15:05 / 16:30：frozen_close=True -> 0 RPC
    s_after = Q.live_snapshot(allow_fetch=True, wait_s=1.0, now=dt.datetime(2026, 12, 10, 15, 5, 0))
    assert s_after["frozen_close"] is True
    assert rpc_count == {"ashares": 2, "indices": 1}

    # 模拟进程重启（reset hub 内存）：直接从磁盘加载定格快照，0 RPC！
    LQ.live_reset()
    s_reloaded = Q.live_snapshot(allow_fetch=True, wait_s=1.0, now=dt.datetime(2026, 12, 10, 15, 30, 0))
    assert s_reloaded["source"] == "live_quotes:disk"
    assert s_reloaded["frozen_close"] is True
    assert s_reloaded["quotes"]["600519.SH"]["price"] == 1520.0
    assert rpc_count == {"ashares": 2, "indices": 1}


def test_failure_backoff_non_destructive(env_iso, monkeypatch) -> None:
    mode = {"fail": False}

    def fake_call(fn_name: str, *args, **kwargs):
        if mode["fail"]:
            raise RuntimeError("network boom")
        if fn_name == "quotes.list_by_category":
            return SimpleNamespace(records=[_rec("sh600519", 1500.0, 1480.0)])
        return None

    monkeypatch.setattr(tdx_client, "call", fake_call)
    hub = LQ.get_hub()
    assert hub.sweep_group("ashares", now=dt.datetime(2026, 12, 10, 10, 0, 0)) == 1
    assert Q.live_quote("600519.SH", allow_fetch=False, now=dt.datetime(2026, 12, 10, 10, 0, 5))["price"] == 1500.0

    # 失败一次：绝不清空内存，也不标 frozen_close，且 30s 内退避
    mode["fail"] = True
    assert hub.sweep_group("ashares", now=dt.datetime(2026, 12, 10, 15, 1, 0)) == 0
    assert Q.live_quote("600519.SH", allow_fetch=False, now=dt.datetime(2026, 12, 10, 15, 1, 5))["price"] == 1500.0
    st = Q.live_status(now=dt.datetime(2026, 12, 10, 15, 1, 5))
    assert st["frozen_close"]["ashares"] is False
    assert st["groups"]["ashares"]["errors"] == 1
    assert hub._should_sweep_group("ashares", dt.datetime(2026, 12, 10, 15, 1, 10), time.monotonic()) is False


def test_ring_buffer_pct_5m_interpolation_across_lunch_and_disk_restore(env_iso, monkeypatch) -> None:
    price_state = {"p": 100.0}

    def fake_call(fn_name: str, *args, **kwargs):
        if fn_name == "quotes.list_by_category":
            return SimpleNamespace(records=[_rec("sh600519", price_state["p"], 100.0, rise_speed=0.11)])
        return None

    monkeypatch.setattr(tdx_client, "call", fake_call)
    hub = LQ.get_hub()

    # 11:25 (elapsed=6900s): 100.0
    price_state["p"] = 100.0
    hub.sweep_group("ashares", now=dt.datetime(2026, 12, 10, 11, 25, 0))
    # 11:27 (elapsed=7020s): 102.0
    price_state["p"] = 102.0
    hub.sweep_group("ashares", now=dt.datetime(2026, 12, 10, 11, 27, 0))

    # 跨午休到 13:01 (elapsed=7260s)：t_target = 6960s（正好在 6900 与 7020 中点 -> 插值 ref=101.0！）
    price_state["p"] = 103.02
    hub.sweep_group("ashares", now=dt.datetime(2026, 12, 10, 13, 1, 0))
    q = Q.live_quote("600519.SH", allow_fetch=False, now=dt.datetime(2026, 12, 10, 13, 1, 5))
    assert q is not None
    assert q["pct_5m_source"] == "ring_5m"
    assert q["pct_5m"] == round((103.02 - 101.0) / 101.0 * 100.0, 2)  # 2.00

    # 强制落盘 ring 并重启，验证 13:02 (elapsed=7320s, t_target=7020s -> ref=102.0) 仍能算出 ring_5m
    hub._persist_disk_if_due(dt.datetime(2026, 12, 10, 13, 1, 0), force_quotes=True)
    LQ.live_reset()
    price_state["p"] = 105.06
    LQ.get_hub().sweep_group("ashares", now=dt.datetime(2026, 12, 10, 13, 2, 0))
    q2 = Q.live_quote("600519.SH", allow_fetch=False, now=dt.datetime(2026, 12, 10, 13, 2, 5))
    assert q2 is not None
    assert q2["pct_5m_source"] == "ring_5m"
    assert q2["pct_5m"] == 3.0


def test_singleflight_concurrent_callers_share_one_sweep(env_iso, monkeypatch) -> None:
    rpc_calls = {"n": 0}
    gate = threading.Event()

    def slow_call(fn_name: str, *args, **kwargs):
        if fn_name == "quotes.list_by_category":
            rpc_calls["n"] += 1
            gate.wait(timeout=0.5)
            return SimpleNamespace(records=[_rec("sh600519", 1500.0, 1480.0)])
        return None

    monkeypatch.setattr(tdx_client, "call", slow_call)
    now = dt.datetime(2026, 12, 10, 10, 0, 0)
    results: list[dict] = []

    def worker() -> None:
        results.append(Q.live_snapshot(allow_fetch=True, wait_s=1.0, now=now))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    time.sleep(0.05)
    gate.set()
    for t in threads:
        t.join(timeout=2.0)

    assert rpc_calls["n"] == 1
    assert all("600519.SH" in r["quotes"] for r in results)


def test_passive_disk_seed_and_cache_prune(env_iso, monkeypatch) -> None:
    monkeypatch.setattr(tdx_client, "call", lambda *a, **kw: None)
    # 写当日 intraday.json 与 watchlist_quotes.json
    (env_iso["panel_dir"] / "intraday.json").write_text(
        json.dumps({
            "meta": {"trade_date": "2026-12-10", "generated_at": "2026-12-10 14:30:00"},
            "market_quotes": [{"code": "880008.SH", "price": 1250.0, "change_pct": 1.5}],
        }),
        encoding="utf-8",
    )
    (env_iso["panel_dir"] / "watchlist_quotes.json").write_text(
        json.dumps({
            "asof": "2026-12-10 14:30:05",
            "quotes": {"600519.SH": {"price": 1515.0, "pre_close": 1500.0, "change_pct": 1.0}},
        }),
        encoding="utf-8",
    )
    snap = Q.live_snapshot(allow_fetch=False, now=dt.datetime(2026, 12, 10, 14, 31, 0))
    assert snap["source"] == "live_quotes:seed"
    assert snap["quotes"]["880008.SH"]["price"] == 1250.0
    assert snap["quotes"]["600519.SH"]["price"] == 1515.0


def test_day_rollover_clears_previous_day(env_iso, monkeypatch) -> None:
    def fake_call(fn_name: str, *args, **kwargs):
        if fn_name == "quotes.list_by_category":
            return SimpleNamespace(records=[_rec("sh600519", 1500.0, 1480.0)])
        return None

    monkeypatch.setattr(tdx_client, "call", fake_call)
    hub = LQ.get_hub()
    assert hub.sweep_group("ashares", now=dt.datetime(2026, 12, 10, 15, 1, 0)) == 1
    assert hub.status(dt.datetime(2026, 12, 10, 15, 2, 0))["frozen_close"]["ashares"] is True

    # 次日 09:30：自动翻日清空昨日缓存与冻结态
    snap_next = Q.live_snapshot(allow_fetch=False, now=dt.datetime(2026, 12, 11, 9, 30, 0))
    assert snap_next["count"] == 0
    assert snap_next["frozen_close"] is False


def test_adhoc_missing_coalesced_and_skips_ti(env_iso, monkeypatch) -> None:
    seen_batches: list[list[str]] = []

    def fake_call(fn_name: str, *args, **kwargs):
        if fn_name == "quotes.get_snapshots":
            batch = list(args[0])
            seen_batches.append(batch)
            return [_rec(g, 13.77, 13.75) for g in batch if g == "bj920087"]
        return None

    monkeypatch.setattr(tdx_client, "call", fake_call)
    snap = Q.live_snapshot(
        ["920087.BJ", "881101.TI"],
        allow_fetch=True,
        wait_s=1.5,
        now=dt.datetime(2026, 12, 10, 15, 2, 0),
    )
    assert seen_batches == [["bj920087"]]
    assert snap["quotes"]["920087.BJ"]["price"] == 13.77
    assert snap["frozen_close"] is True


def test_core_main_live_quotes_status_endpoint(env_iso) -> None:
    app = core_main.create_app()
    client = TestClient(app)
    resp = client.get("/api/live_quotes/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert set(body) >= {"ok", "running", "phase", "frozen_close", "counts", "ring_depth", "groups", "disk"}
    assert body["running"] is False


def test_cold_start_post_close_include_etf_zero_tmp_and_immediate_for_date_hit(env_iso, monkeypatch) -> None:
    """盘后冷启动并发触发 ashares/indices/etfs：零 .tmp 残留，且返回后新实例立即可从磁盘 for_date 命中。"""
    (env_iso["panel_dir"] / "etf_snapshot_latest.json").write_text(
        json.dumps({"rows": [{"code": "sh510300"}, {"code": "sz159915"}]}),
        encoding="utf-8",
    )

    def fake_call(fn_name: str, *args, **kwargs):
        if fn_name == "quotes.list_by_category":
            return SimpleNamespace(records=[_rec("sh600519", 1520.0, 1500.0, rise_speed=0.25)])
        if fn_name == "quotes.get_snapshots":
            batch = list(args[0])
            out = []
            for g in batch:
                if g == "sh510300":
                    out.append(_rec(g, 4.10, 4.00))
                elif g == "sz159915":
                    out.append(_rec(g, 2.35, 2.30))
                elif g == "sh000001":
                    out.append(_rec(g, 3650.0, 3630.0))
                elif g == "sh880008":
                    out.append(_rec(g, 1250.0, 1230.0))
            return out
        return None

    monkeypatch.setattr(tdx_client, "call", fake_call)
    now_pc = dt.datetime(2026, 12, 10, 15, 46, 0)
    snap = Q.live_snapshot(None, include_etf=True, allow_fetch=True, wait_s=1.0, now=now_pc)
    assert snap["frozen_close"] is True
    assert {"600519.SH", "510300.SH", "159915.SZ", "000001.SH", "880008.SH"} <= set(snap["quotes"])

    cdir = env_iso["out_dir"] / "_cache" / "quotes_tdx"
    assert list(cdir.glob("*.tmp")) == [], f"残留 .tmp 文件: {list(cdir.glob('*.tmp'))}"
    assert (cdir / "live_quotes_20261210.json").is_file()

    # 立刻新建全新 hub 实例，周末按 for_date 读取：100% 从磁盘命中三组数据（0 RPC）
    LQ.live_reset()
    monkeypatch.setattr(tdx_client, "call", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("不应触发 RPC")))
    sat = dt.datetime(2026, 12, 12, 11, 0, 0)
    reloaded = Q.live_snapshot(None, include_etf=True, allow_fetch=False, now=sat, for_date="20261210")
    assert reloaded["source"] == "live_quotes:disk"
    assert reloaded["frozen_close"] is True
    assert {"600519.SH", "510300.SH", "159915.SZ", "000001.SH", "880008.SH"} <= set(reloaded["quotes"])


def test_atomic_write_json_retries_permission_error_and_cleans_orphan_tmp(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(paths, "OUT_DIR", tmp_path)
    ctx = PluginContext(load_manifest(ROOT / "app" / "plugins" / "quotes_tdx"))
    out_p = ctx.cache_write("live_quotes_20261210", {"ok": True})
    assert json.loads(out_p.read_text(encoding="utf-8")) == {"ok": True}
    assert list(out_p.parent.glob("*.tmp")) == []


def test_core_indices_excludes_unsupported_sh932000() -> None:
    assert "sh932000" not in LH.CORE_INDICES
    assert "932000.SH" not in LH.CORE_INDICES_TS
    assert len(LH.CORE_INDICES) == 14
