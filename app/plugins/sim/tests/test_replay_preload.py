# -*- coding: utf-8 -*-
"""tests for app/plugins/sim/replay_preload.py & replay T-1 caching.

覆盖验收红线：
  1. 预加载前后 `_build_panic_live_replay` 数值 100% 一致（盘中多时刻 + 收盘）；
  2. 严格零未来泄露（盘前无当日点、盘中截断 <= as_of_time、修改未来 bar 不影响当前结果）；
  3. 半日分块预加载（half="am" -> 跨 11:30->13:00 自动预热 pm -> stop 清理缓存）；
  4. ThreadPoolExecutor 容错并行（单子任务异常不影响主预热，状态降级为 partial）；
  5. 耗时对比：命中预加载表后 `_build_panic_live_replay` 单次切片 < 5ms；
  6. `emotion/source.py` 回放态 T-1 缓存按 watermark 隔离且零污染实盘缓存。
"""
from __future__ import annotations

import copy
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from app.core.contract import SimContext, get_hook, register_hook
from app.plugins.emotion import source as emotion_source
from app.plugins.sim import replay as _replay
from app.plugins.sim import replay_preload as _preload


def _make_1m_bars(
    *,
    up_base: int = 2600,
    total_est: int = 5000,
    amt_per_bar: float = 4.0e9,
    c6_base: int = 50,
    c9_base: float = 1000.0,
    mutate_pm: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    """生成完整 240 根 09:30..11:30 + 13:00..15:00 的合成 880005/06/09 1m 序列。"""
    b5: list[dict[str, Any]] = []
    b6: list[dict[str, Any]] = []
    b9: list[dict[str, Any]] = []
    times: list[tuple[int, str]] = []
    for hh, m0, m1 in ((9, 30, 59), (10, 0, 59), (11, 0, 30), (13, 0, 59), (14, 0, 59)):
        for mm in range(m0, m1 + 1):
            times.append((hh * 100 + mm, f"{hh:02d}:{mm:02d}"))
    times.append((1500, "15:00"))

    for idx, (hm, t_lbl) in enumerate(times):
        delta = (idx % 37) - 18
        if mutate_pm and hm >= 1300:
            delta += 900
        up_i = max(200, min(total_est - 200, up_base + delta * 15))
        flat_i = 120 + (idx % 15)
        b5.append({
            "hhmm": hm,
            "time": t_lbl,
            "open": float(up_i - 5),
            "high": float(total_est if idx == 0 else up_i + 10),
            "low": float(flat_i),
            "close": float(up_i),
            "amount": amt_per_bar * (1.0 + (idx % 5) * 0.05),
        })
        b6.append({
            "hhmm": hm,
            "time": t_lbl,
            "close": float(c6_base + (idx % 20)),
        })
        med_shift = (idx - 100) * 0.08 + (50.0 if (mutate_pm and hm >= 1300) else 0.0)
        b9.append({
            "hhmm": hm,
            "time": t_lbl,
            "close": round(c9_base + med_shift, 4),
        })
    return {"880005.SH": b5, "880006.SH": b6, "880009.SH": b9}


def _make_store_doc(n_hist: int = 260, d8: str = "20261210") -> dict[str, Any]:
    series: list[dict[str, Any]] = []
    # 生成 n_hist 条严格 < d8 的历史行（20250101..20261209）
    for i in range(n_hist):
        day_num = 20250101 + i
        if str(day_num) >= d8:
            day_num = int(d8) - (n_hist - i)
        up_pct = 20.0 + (i % 60)
        med_pct = -3.0 + (i % 60) * 0.1
        ld_pct = 0.05 + (i % 20) * 0.03
        amt = 1.0e12 + (i % 10) * 5.0e10
        series.append({
            "date": f"{day_num:08d}",
            "up": int(5000 * up_pct / 100.0),
            "down": int(5000 * (100.0 - up_pct) / 100.0),
            "up_pct": round(up_pct, 4),
            "limit_down": int(5000 * ld_pct / 100.0),
            "limit_down_pct": round(ld_pct, 4),
            "limit_up": 40 + (i % 50),
            "median_pct": round(med_pct, 4),
            "amount": amt,
            "amount_ratio": round(0.8 + (i % 10) * 0.05, 4),
            "panic": round(30.0 + (i % 50), 2),
            "state": "正常",
        })
    series.sort(key=lambda r: r["date"])
    return {"meta": {"source": "test"}, "series": series}


class _FakeMemCache:
    def __init__(self, pc9: float = 1000.0) -> None:
        self._pc9 = pc9
        self.batch_calls: list[tuple[str, list[str], list[str]]] = []

    def batch_load_1m_days(self, sid: str, codes: list[str], days: list[str]) -> None:
        self.batch_calls.append((sid, list(codes), list(days)))

    def get_880009_prev_close(self, sid: str, d8: str) -> float:
        return self._pc9


class _FakeMD:
    def __init__(
        self,
        *,
        d8: str = "20261210",
        prev_d8: str = "20261209",
        bars_today: dict[str, list[dict[str, Any]]] | None = None,
        bars_prev: dict[str, list[dict[str, Any]]] | None = None,
    ) -> None:
        self.d8 = d8
        self.prev_d8 = prev_d8
        self.bars_by_day = {
            d8: bars_today if bars_today is not None else _make_1m_bars(),
            prev_d8: bars_prev if bars_prev is not None else _make_1m_bars(up_base=2400, amt_per_bar=3.6e9),
        }
        self.mem_cache = _FakeMemCache(pc9=1000.0)
        self.ctx = None
        self.prewarm_calls: list[tuple[str, str]] = []
        self.intraday_calls = 0

    def prev_trading_date(self, d8: str) -> str:
        return self.prev_d8 if d8 == self.d8 else ""

    def prewarm_day(self, sid: str, d8: str, watch_codes: list[str] | None = None) -> None:
        self.prewarm_calls.append((sid, d8))

    def get_intraday_1m(
        self,
        code: str,
        d8: str,
        *,
        as_of_time: int = 1500,
        session_id: str = "default",
    ) -> dict[str, Any]:
        self.intraday_calls += 1
        day_map = self.bars_by_day.get(d8) or {}
        src = day_map.get(code) or []
        bars = [b for b in src if int(b["hhmm"]) <= int(as_of_time)]
        return {"code": code, "date": d8, "freq": "1m", "bars": bars, "prev_close": 1000.0}

    def get_daily_bars(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return []


def test_panic_preloaded_matches_non_preloaded_exactly(monkeypatch: pytest.MonkeyPatch) -> None:
    """预加载 O(1) 切片与非预加载逐分钟现算结果 100% 数值一致（覆盖早盘/午盘/收盘多时刻）。"""
    sid = "t_eq_sid"
    d8 = "20261210"
    md = _FakeMD(d8=d8)
    store_doc = _make_store_doc(260, d8=d8)
    _preload.clear_session_preload(sid)

    try:
        # 1. 先强制禁用预加载表，采集基线结果
        baseline: dict[str, dict[str, Any]] = {}
        monkeypatch.setattr(_preload, "get_panic_day_cache", lambda *a, **kw: None)
        monkeypatch.setattr(_preload, "build_panic_day_table", lambda *a, **kw: None)
        for hms in ("09:30:00", "10:15:00", "11:30:00", "13:05:00", "14:30:00", "14:59:00", "15:00:00"):
            sc = SimContext(mode="replay", session_id=sid, as_of_date=d8, as_of_time=hms, daily_watermark="20261209")
            baseline[hms] = _replay._build_panic_live_replay(md, store_doc, None, None, sc)  # noqa: SLF001

        # 2. 恢复预加载引擎，预热全日并比对每个时刻
        monkeypatch.undo()
        st = _preload.preload_replay_day(None, md, sid, d8, half="full", store_doc=store_doc)
        assert st["status"] in ("ready", "partial")
        assert st["am_ready"] is True
        assert st["pm_ready"] is True
        assert st["tasks"]["panic"] == "ok"

        calls_before = md.intraday_calls
        for hms, exp in baseline.items():
            sc = SimContext(mode="replay", session_id=sid, as_of_date=d8, as_of_time=hms, daily_watermark="20261209")
            got = _replay._build_panic_live_replay(md, store_doc, None, None, sc)  # noqa: SLF001
            assert got == exp, f"Mismatch at {hms}"
        # 命中预加载缓存后，盘中切片不再触发任何 get_intraday_1m 查询
        assert md.intraday_calls == calls_before
    finally:
        _preload.clear_session_preload(sid)


def test_panic_preload_zero_future_leakage() -> None:
    """零未来泄露：盘前无当日数据；上午结果不随下午 bar 篡改而变化。"""
    d8 = "20261210"
    store_doc = _make_store_doc(260, d8=d8)
    md_a = _FakeMD(d8=d8, bars_today=_make_1m_bars(mutate_pm=False))
    md_b = _FakeMD(d8=d8, bars_today=_make_1m_bars(mutate_pm=True))

    try:
        _preload.preload_replay_day(None, md_a, "leak_a", d8, half="full", store_doc=store_doc)
        _preload.preload_replay_day(None, md_b, "leak_b", d8, half="full", store_doc=store_doc)

        # 盘前 09:25 严格返回 T-1 且 intraday_series 为空
        sc_pre = SimContext(mode="replay", session_id="leak_a", as_of_date=d8, as_of_time="09:25:00", daily_watermark="20261209")
        r_pre = _replay._build_panic_live_replay(md_a, store_doc, None, None, sc_pre)  # noqa: SLF001
        assert r_pre is not None
        assert r_pre["intraday_series"] == []
        assert str(r_pre["trade_date"]) < d8

        # 上午 10:30：即使 md_b 下午 13:00+ 的 bar 被大幅篡改，10:30 结果必须 100% 相同
        sc_a = SimContext(mode="replay", session_id="leak_a", as_of_date=d8, as_of_time="10:30:00", daily_watermark="20261209")
        sc_b = SimContext(mode="replay", session_id="leak_b", as_of_date=d8, as_of_time="10:30:00", daily_watermark="20261209")
        ra = _replay._build_panic_live_replay(md_a, store_doc, None, None, sc_a)  # noqa: SLF001
        rb = _replay._build_panic_live_replay(md_b, store_doc, None, None, sc_b)  # noqa: SLF001
        assert ra == rb
        assert all(p["t"] <= "10:30" for p in ra["intraday_series"])

        # 下午 14:00：篡改应生效，证明两组数据确实不同
        sc_a2 = SimContext(mode="replay", session_id="leak_a", as_of_date=d8, as_of_time="14:00:00", daily_watermark="20261209")
        sc_b2 = SimContext(mode="replay", session_id="leak_b", as_of_date=d8, as_of_time="14:00:00", daily_watermark="20261209")
        ra2 = _replay._build_panic_live_replay(md_a, store_doc, None, None, sc_a2)  # noqa: SLF001
        rb2 = _replay._build_panic_live_replay(md_b, store_doc, None, None, sc_b2)  # noqa: SLF001
        assert ra2["value"] != rb2["value"]
    finally:
        _preload.clear_session_preload("leak_a")
        _preload.clear_session_preload("leak_b")


def test_half_day_preload_and_clear() -> None:
    """半日分块：先预热 am（<=11:30），跨过 11:30->13:00 自动预热 pm，stop 彻底清理。"""
    sid = "t_half_sid"
    d8 = "20261210"
    md = _FakeMD(d8=d8)
    store_doc = _make_store_doc(260, d8=d8)
    _preload.clear_session_preload(sid)

    try:
        st_am = _preload.preload_replay_day(None, md, sid, d8, half="am", store_doc=store_doc)
        assert st_am["half"] == "am"
        assert st_am["am_ready"] is True
        assert st_am["pm_ready"] is False
        c_am = _preload.get_panic_day_cache(sid, d8, cutoff_hhmm=1130, store_doc=store_doc)
        assert c_am is not None and c_am["max_hhmm"] == 1130
        assert _preload.get_panic_day_cache(sid, d8, cutoff_hhmm=1305, store_doc=store_doc) is None

        # 仍在上午不触发下半场预热
        assert _preload.ensure_half_preloaded(None, md, sid, d8, 1130) is None

        # 跨入 13:00 自动预热下半场
        st_pm = _preload.ensure_half_preloaded(None, md, sid, d8, 1300)
        assert st_pm is not None
        assert st_pm["half"] == "full"
        assert st_pm["am_ready"] is True
        assert st_pm["pm_ready"] is True
        assert _preload.get_preload_status(sid)["pm_ready"] is True

        # stop_campaign 清理会话缓存
        _preload.clear_session_preload(sid)
        assert _preload.get_preload_status(sid)["status"] == "idle"
        assert _preload.get_panic_day_cache(sid, d8, cutoff_hhmm=1000) is None
    finally:
        _preload.clear_session_preload(sid)


def test_parallel_preload_fault_tolerance() -> None:
    """ThreadPoolExecutor 并行容错：外盘钩子抛异常时，主预热仍成功并标记 partial。"""
    sid = "t_fault_sid"
    d8 = "20261210"
    md = _FakeMD(d8=d8)
    store_doc = _make_store_doc(260, d8=d8)
    orig_glb = get_hook("intraday.preload_replay_global_indices")

    def _boom(_d8: str) -> dict[str, Any]:
        raise RuntimeError("network down")

    register_hook("intraday.preload_replay_global_indices", _boom)
    try:
        st = _preload.preload_replay_day(None, md, sid, d8, half="full", store_doc=store_doc)
        assert st["tasks"]["market_1m"] == "ok"
        assert st["tasks"]["panic"] == "ok"
        assert st["tasks"]["global_indices"] == "error"
        assert st["status"] == "partial"
    finally:
        if orig_glb is not None:
            register_hook("intraday.preload_replay_global_indices", orig_glb)
        else:
            from app.core import contract as _contract
            _contract._HOOKS.pop("intraday.preload_replay_global_indices", None)  # noqa: SLF001
        _preload.clear_session_preload(sid)


def test_panic_preload_latency_under_5ms(monkeypatch: pytest.MonkeyPatch) -> None:
    """性能验收：命中预加载后 `_build_panic_live_replay` 单次切片耗时 < 5ms 且显著快于未预加载。"""
    sid = "t_perf_sid"
    d8 = "20261210"
    md = _FakeMD(d8=d8)
    store_doc = _make_store_doc(260, d8=d8)
    _preload.clear_session_preload(sid)

    try:
        # 1. 未预加载：连续 10 次 14:30 现算
        monkeypatch.setattr(_preload, "get_panic_day_cache", lambda *a, **kw: None)
        monkeypatch.setattr(_preload, "build_panic_day_table", lambda *a, **kw: None)
        sc = SimContext(mode="replay", session_id=sid, as_of_date=d8, as_of_time="14:30:00", daily_watermark="20261209")
        t0 = time.perf_counter()
        for _ in range(5):
            _replay._build_panic_live_replay(md, store_doc, None, None, sc)  # noqa: SLF001
        cold_ms = (time.perf_counter() - t0) * 1000.0 / 5.0

        # 2. 预加载后：连续 50 次 O(1) 切片
        monkeypatch.undo()
        _preload.preload_replay_day(None, md, sid, d8, half="full", store_doc=store_doc)
        t1 = time.perf_counter()
        for _ in range(50):
            _replay._build_panic_live_replay(md, store_doc, None, None, sc)  # noqa: SLF001
        hot_ms = (time.perf_counter() - t1) * 1000.0 / 50.0

        assert hot_ms < 5.0, f"Preloaded panic slice too slow: {hot_ms:.2f}ms"
        assert hot_ms < cold_ms * 0.25, f"Expected >=4x speedup: hot={hot_ms:.2f}ms vs cold={cold_ms:.2f}ms"
    finally:
        _preload.clear_session_preload(sid)


def test_emotion_replay_cache_isolated_and_watermark_safe(tmp_path: Path) -> None:
    """emotion/source.py 回放态 T-1 缓存：按 wm8 严格隔离、零未来泄露、不污染实盘缓存。"""
    db_path = tmp_path / "track_pool.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, "
        "PRIMARY KEY (ts_code, trade_date))"
    )
    dates = ["20261205", "20261208", "20261209", "20261210"]
    rows = []
    for code in ("000001.SZ", "600000.SH", "600519.SH"):
        for idx, d in enumerate(dates):
            px = 10.0 + idx * 0.5
            rows.append((code, d, px, px * 1.02, px * 0.98, px * 1.01))
    conn.executemany("INSERT INTO kline VALUES (?, ?, ?, ?, ?, ?)", rows)
    conn.commit()

    emotion_source.clear_cache()
    try:
        res1 = emotion_source.prewarm_replay(conn, wm8="20261208")
        assert res1["ok"] is True
        assert res1["days"] == 1  # 20261205 为昨收基准，产出 20261208（严格 <= 20261208）

        res2 = emotion_source.prewarm_replay(conn, wm8="20261209")
        assert res2["ok"] is True
        assert res2["days"] == 2  # 产出 20261208, 20261209（绝不泄露 20261210）

        # 实盘内存缓存必须保持空白（绝不污染）
        assert emotion_source._DAILY_MEM_CACHE == {}  # noqa: SLF001
        assert len(emotion_source._REPLAY_MEM_CACHE) == 2  # noqa: SLF001
        for (wm_k, _, _), cached_doc in emotion_source._REPLAY_MEM_CACHE.items():  # noqa: SLF001
            assert all(str(d["trade_date"]) <= wm_k for d in cached_doc["days"])
    finally:
        conn.close()
        emotion_source.clear_cache()


def test_preload_wait_budget_and_cancel_on_clear(monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTP 启动路径传入 wait_budget_s 时，慢 AMV 不阻塞主响应，clear_session_preload 协同取消且不复活状态。"""
    import threading
    from app.plugins.sim import replay_amv as _replay_amv

    sid = "t_budget_sid"
    d8 = "20261210"
    md = _FakeMD(d8=d8)
    store_doc = _make_store_doc(260, d8=d8)
    _preload.clear_session_preload(sid)

    started = threading.Event()
    saw_cancel = threading.Event()

    def _slow_amv(_md: Any, _sid: str, _d8: str, half: str = "full", *, cancel_event: Any = None) -> dict[str, Any]:
        started.set()
        if cancel_event is not None and cancel_event.wait(timeout=3.0):
            saw_cancel.set()
            return {"ok": False, "cancelled": True, "date": _d8}
        return {"ok": True, "date": _d8}

    monkeypatch.setattr(_replay_amv, "preload_day", _slow_amv)
    try:
        t0 = time.perf_counter()
        st = _preload.preload_replay_day(None, md, sid, d8, half="full", store_doc=store_doc, wait_budget_s=0.3)
        elapsed = time.perf_counter() - t0
        assert elapsed < 1.5, f"wait_budget_s 未生效，耗时 {elapsed:.2f}s"
        assert st["tasks"]["market_1m"] == "ok"
        assert st["tasks"]["panic"] == "ok"
        assert st["tasks"]["amv"] == "loading"
        assert st["status"] == "loading"
        assert started.wait(timeout=1.0)

        _preload.clear_session_preload(sid)
        assert saw_cancel.wait(timeout=1.0)
        assert _preload.get_preload_status(sid)["status"] == "idle"
    finally:
        _preload.clear_session_preload(sid)
