# -*- coding: utf-8 -*-
"""tools/daxiao/jzz_build.py & eltdx_data.py 回归单测：指数韧性、分档披露期TTL、pepb增量、F10独立预算、低并发SQLite安全与诚实熔断。"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tools" / "daxiao") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools" / "daxiao"))

import pytest

pytest.importorskip("eltdx")
from tools.daxiao import eltdx_data as ed  # noqa: E402
from tools.daxiao import jzz_build as jb  # noqa: E402


def _make_series(code: str, day: str = "2026-12-14", close: float = 3998.25, pe: float = 13.05):
    return {
        "code": code,
        "dates": [f"2026-11-{i:02d}" for i in range(1, 25)] + [day],
        "closes": [close - 20 + i for i in range(24)] + [close],
        "pe": [(f"2026-11-{i:02d}", pe - 0.5 + i * 0.02) for i in range(1, 25)] + [(day, pe)],
    }


def _seed_pepb_history(cache: ed.EltCache, code6: str, ind: str = "1", n: int = 300, last_day: str = "2026-12-21", fetched_at: str = "2026-12-21 16:35:00"):
    rows = [(f"2024-{(i // 28) % 12 + 1:02d}-{i % 28 + 1:02d}", 1.20 + (i % 20) * 0.05, 35.0) for i in range(n - 1)]
    rows.append((last_day, 1.35, 38.5))
    dedup = sorted({r[0]: r for r in rows}.values(), key=lambda x: x[0])
    while len(dedup) < n:
        idx = len(dedup)
        dedup.insert(0, (f"2018-{(idx // 28) % 12 + 1:02d}-{idx % 28 + 1:02d}", 0.95, 25.0))
    dedup = sorted({r[0]: r for r in dedup}.values(), key=lambda x: x[0])
    cache.put_pepb(code6, ind, dedup, fetched_at, replace=True)
    cache.conn.execute(
        "insert or replace into fetch_log(code,interface,run_date,fetched_at,ok,error) values(?,?,?,?,1,null)",
        (code6, f"pepb_{ind}", last_day.replace("-", ""), fetched_at),
    )
    cache.conn.commit()


def test_prefer_direct_domestic_hosts():
    assert jb._prefer_direct("https://www.csindex.com.cn/csindex-home/perf/index-perf") is True
    assert jb._prefer_direct("https://danjuanfunds.com/djapi/index_eva/pe_history/SZ399006") is True
    assert jb._prefer_direct("http://push2his.eastmoney.com/api/qt/stock/kline/get") is True
    assert jb._prefer_direct("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get") is True
    assert jb._prefer_direct("https://example.com/api") is False


def test_fetch_all_indices_rescues_transient_failures_and_falls_back_honestly(tmp_path, monkeypatch):
    cache_dir = tmp_path / "http"
    cache_dir.mkdir(parents=True)
    monkeypatch.setattr(jb, "HTTP_CACHE_DIR", cache_dir)
    monkeypatch.setattr(jb.time, "sleep", lambda *_a, **_k: None)

    prior_doc = {
        "data": [
            {"tradeDate": f"202611{i:02d}", "close": 4900.0 + i, "peg": 15.5 + i * 0.05}
            for i in range(1, 25)
        ] + [{"tradeDate": "20261210", "close": 4974.14, "peg": 16.15}]
    }
    (cache_dir / "csi_000985_20261210.json").write_text(json.dumps(prior_doc), encoding="utf-8")

    calls = {}

    def fake_fetch_csi(code, start="20120101", force=False, timeout=30.0, retries=2):
        calls[code] = calls.get(code, 0) + 1
        if code == "000001" and calls[code] == 1:
            raise RuntimeError("transient timeout")
        if code == "000985":
            raise RuntimeError("persistent timeout")
        if code == "000016":
            raise RuntimeError("persistent timeout no cache")
        return _make_series(code, day="2026-12-14")

    def fake_fetch_sz(code, dj_code, force=False, timeout=30.0, retries=2):
        return _make_series(code, day="2026-12-14")

    monkeypatch.setattr(jb, "fetch_csi", fake_fetch_csi)
    monkeypatch.setattr(jb, "fetch_sz_index", fake_fetch_sz)

    csi = jb.fetch_all_indices(target_iso="2026-12-14", target_trade=True, attempts=1, retry_wait_s=0.0, rescue_wait_s=0.0)
    assert "000001" in csi and not csi["000001"].get("stale_cache")
    assert calls["000001"] == 2
    assert "000985" in csi and csi["000985"].get("stale_cache") is True
    assert csi["000985"]["pe"][-1][0] == "2026-12-10"
    assert "000016" not in csi

    b2 = jb.build_branch2(csi, "2026-12-14", "2026-12-14")
    by_code = {r["code"]: r for r in b2["rows"]}
    assert by_code["000001"]["close"] is not None and not by_code["000001"].get("stale_cache")
    assert by_code["000985"]["close"] == 4974.14
    assert by_code["000985"]["pe_as_of"] == "2026-12-10"
    assert by_code["000985"]["stale_cache"] is True
    assert "2026-12-10" in (by_code["000985"].get("note") or "")
    assert by_code["000016"]["close"] is None
    assert by_code["000016"]["note"] == "指数估值序列不可用"


def test_finance_and_dividend_ttl_tiers_and_disclosure_anti_miss(tmp_path):
    # 1. 非披露期且三季报已入库 -> 24..30 天长缓存
    ttl_off = ed.finance_ttl_days("600519", "2026-12-22", "2026-09-30")
    assert 24 <= ttl_off <= 30

    # 2. 进入年报披露窗（1月15日-3月）仍停在三季报 -> 缩短为 3..5 天高频轮询
    ttl_ann = ed.finance_ttl_days("600519", "2027-01-20", "2026-09-30")
    assert 3 <= ttl_ann <= 5
    # 年报已在 3 月披露后 -> 3 月内恢复 24..30 天；但 4 月一季报窗口开启又自动降回 3..5 天！
    assert 24 <= ed.finance_ttl_days("600519", "2027-03-25", "2026-12-31") <= 30
    assert 3 <= ed.finance_ttl_days("600519", "2027-04-05", "2026-12-31") <= 5

    # 3. 跨月防踏空：5 月 2 日法定截止日已过但缓存仍无一季报 -> 强制 2 天短重试，绝不漏季报
    assert ed.finance_ttl_days("600519", "2027-05-02", "2026-12-31") == 2
    assert ed.finance_ttl_days("600519", "2027-09-02", "2027-03-31") == 2
    assert ed.finance_ttl_days("600519", "2027-11-02", "2027-06-30") == 2

    # 4. 分红 TTL：有预案未定除息日 5..7 天；已实施高峰月 10..14 天；平季 18..24 天
    pending_div = [{"rq": "2026-06-30", "plan": "10派6.5元", "ex_date": None}]
    settled_div = [{"rq": "2026-06-30", "plan": "10派6.5元", "ex_date": "2026-09-18"}]
    assert 5 <= ed.dividend_ttl_days("600036", "2026-10-15", pending_div) <= 7
    assert 10 <= ed.dividend_ttl_days("600036", "2026-12-22", settled_div) <= 14
    assert 18 <= ed.dividend_ttl_days("600036", "2026-10-15", settled_div) <= 24

    # 5. 验证缓存过期后能正常触发刷新，且 0 分红股在 TTL 内不会天天空转重拉
    cache = ed.EltCache(tmp_path / "eltdx.sqlite")
    try:
        cache.conn.execute(
            "insert into fetch_log(code,interface,run_date,fetched_at,ok,error) values('600100','dividend','20261221','2026-12-21 16:35:00',1,null)"
        )
        cache.conn.commit()
        # 昨日刚拉过且无分红记录 -> 今日命中缓存不空转
        assert ed.build_div_jobs(cache, ["600100.SH"], "2026-12-22", full=False) == []
        # 超过分红 TTL（例如 20 天后）-> 正常过期触发刷新
        assert len(ed.build_div_jobs(cache, ["600100.SH"], "2027-01-15", full=False)) == 1
    finally:
        cache.close()


def test_pepb_incremental_plan_and_new_low_trigger_and_asof_honesty(tmp_path):
    cache = ed.EltCache(tmp_path / "eltdx.sqlite")
    try:
        # 未播种（<250 行）-> 必须拉 full_10y
        assert ed.pepb_sync_plan(cache, "600036", "1", "2026-12-22") == "full_10y"

        # 播种 320 行（历史最低 PB = 0.95，最新日 2026-12-21）
        _seed_pepb_history(cache, "600036", "1", n=320, last_day="2026-12-21", fetched_at="2026-12-21 16:35:00")
        assert cache.pepb_meta("600036", "1")[0] >= 300

        # 次日（2026-12-22）PB=1.30 未破新低、未过 3-5d TTL -> 命中缓存跳过
        assert ed.pepb_sync_plan(cache, "600036", "1", "2026-12-22", live_pb=1.30) is None

        # 核验 asof 诚实性：跳过刷新时 _pepb_stats 用当日实时 PB=1.30 算分位，但 pb_as_of 诚实保持 2026-12-21
        st = jb._pepb_stats(cache, "600036", pe_now=None, pb_now=1.30)
        assert st["pb"] == 1.30
        assert st["pb_as_of"] == "2026-12-21"

        # 若当日实时 PB=0.92 <= 历史最低 0.95 -> 立即穿透 TTL 触发 inc_1y 增量补齐（携带单调尾部水位锚点）！
        assert ed.pepb_sync_plan(cache, "600036", "1", "2026-12-22", live_pb=0.92) == "inc_1y:2026-12-21"

        # 超过 TTL 且缺口 <=340 天 -> 统一使用官方文档窗口 inc_1y；缺口 >340 天 -> full_10y
        assert ed.pepb_sync_plan(cache, "600036", "1", "2026-12-29", live_pb=1.30) == "inc_1y:2026-12-21"
        assert ed.pepb_sync_plan(cache, "600036", "1", "2027-02-20", live_pb=1.30) == "inc_1y:2026-12-21"
        assert ed.pepb_sync_plan(cache, "600036", "1", "2027-12-10", live_pb=1.30) == "full_10y:2026-12-21"

        # 上市 1.0~1.1 年的新股（如 210 个交易日 < 250）：同日重跑与 TTL 内均正常跳过，不天天重拉两页 full_10y
        _seed_pepb_history(cache, "688999", "0", n=210, last_day="2026-12-21", fetched_at="2026-12-21 16:35:00")
        assert ed.pepb_sync_plan(cache, "688999", "0", "2026-12-21") is None
        assert ed.pepb_sync_plan(cache, "688999", "0", "2026-12-22") is None
    finally:
        cache.close()


def test_pepb_tail_monotonic_guard_and_full_page2_anti_wipe_and_global_throttle(tmp_path):
    client = ed.EltClient(interval=0.04, timeout=1.0, workers=3)
    # 1. 验证全局令牌限速不随 workers=3 放大（4 次请求至少间隔 3 * 0.04 = 0.12s）
    t0 = jb.time.monotonic()
    for _ in range(4):
        client._throttle()
    assert (jb.time.monotonic() - t0) >= 0.10

    # 2. 验证 inc_1y 单调尾日守卫：若上游返回滞后旧页（< min_td），显式报错绝不静默标 ok
    client_fast = ed.EltClient(interval=0.0, timeout=1.0, workers=2)
    client_fast.pepb = lambda *_a, **_k: [("2026-01-10", 7.1, 35.0), ("2026-02-03", 7.2, 36.0)]  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="stale pepb tail"):
        client_fast.fetch_interface("600036.SH", "pepb_0", mode="inc_1y:2026-12-21")

    # 3. 验证 full_10y 若 page1 满载但近期 page2 为空，拒绝截断并保护已有缓存不被误删
    client_fast.pepb = lambda _ts, _ind, page=2, **_k: (  # type: ignore[method-assign]
        [(f"2018-{(i // 28) % 12 + 1:02d}-{i % 28 + 1:02d}", 8.0, 30.0) for i in range(1300)] if page == 1 else []
    )
    with pytest.raises(RuntimeError, match="empty page2"):
        client_fast.fetch_interface("600036.SH", "pepb_0", mode="full_10y:2026-12-21")

    # 4. 验证 commit_interface_result 的 0.8 倍行数下限保护：full_10y 返回行数骤降时不清空旧历史
    cache = ed.EltCache(tmp_path / "anti_wipe.sqlite")
    try:
        _seed_pepb_history(cache, "600036", "0", n=300, last_day="2026-12-21", fetched_at="2026-12-21 16:35:00")
        ed.commit_interface_result(
            cache, "600036", "pepb_0", "full_10y:2026-12-21", True,
            [("2026-12-22", 7.5, 42.0)], None, None, "20261222", "2026-12-22 16:35:00", replace_full=True,
        )
        assert cache.pepb_meta("600036", "0")[0] >= 301
    finally:
        cache.close()


def test_compute_elt_deadline_isolates_pre_f10_latency():
    # 步骤 1-5 耗时 120s 不应挤占 960s 的纯 F10 预算
    proc_t0 = 1000.0
    elt_t0 = 1120.0
    dl = jb.compute_elt_deadline(proc_t0, elt_t0, full=False, budget_s=960.0, wall_cap_s=1140.0)
    assert dl == 1120.0 + 960.0  # 2080.0（旧逻辑为 1000+960=1960，白扣 120s）

    # 极端外网阻塞（步骤 1-5 耗时 500s）受外层 1140s 安全帽保护，预留 60s 落盘防 postclose_chain 1200s SIGKILL
    dl_capped = jb.compute_elt_deadline(1000.0, 1500.0, full=False, budget_s=960.0, wall_cap_s=1140.0)
    assert dl_capped == 2140.0

    # --full 模式拥有独立 3600s 播种窗口
    assert jb.compute_elt_deadline(1000.0, 1500.0, full=True) == 1500.0 + 3600.0


def test_concurrent_workers_per_stock_breaker_honest_fail_rate_and_sqlite_integrity(tmp_path):
    cache = ed.EltCache(tmp_path / "eltdx.sqlite")
    client = ed.EltClient(interval=0.0, timeout=1.0, workers=3)
    lock = threading.Lock()
    net_calls = []

    def fake_fetch(ts_code: str, iface: str, mode: str = "", had_dividend: bool = False):
        with lock:
            net_calls.append((ts_code, iface, mode))
        # 600999 持续超时：触发单股连续 2 次失败熔断，后续 3 个财报接口不应再打网络
        if ts_code == "600999.SH":
            raise RuntimeError("TimeoutError: upstream timeout")
        if iface in ("pepb_0", "pepb_1"):
            return [("2026-12-22", 8.5, 42.0)], None
        if iface == "dividend":
            return [{"rq": "2026-06-30", "announce": "2026-08-25", "plan": "10派5元", "eps": 1.2,
                     "roe": 12.0, "payout": 41.0, "ex_date": "2026-09-15", "pay_date": "2026-09-15",
                     "status": "实施", "raw": "{}"}], None
        if iface.startswith("fin_"):
            return [("2026-09-30", {"T039": 100.0, "T062": 40.0})], 0
        raise AssertionError(f"unexpected {iface}")

    client.fetch_interface = fake_fetch  # type: ignore[method-assign]

    jobs = [
        ed.StockJob("600999.SH", "600999", [("pepb_0", "inc_1m"), ("pepb_1", "inc_1m"), ("fin_zcfzb", ""), ("fin_lyb", ""), ("fin_xjllb", "")]),
        *[
            ed.StockJob(f"6000{i:02d}.SH", f"6000{i:02d}", [("pepb_0", "inc_1m"), ("pepb_1", "inc_1m"), ("dividend", ""), ("fin_zcfzb", ""), ("bank_if_nh1", "")])
            for i in range(10, 18)
        ],
    ]
    outcomes = {}
    try:
        stopped, brk = ed.run_stock_jobs(
            cache, client, jobs, run_date="20261222", now="2026-12-22 16:35:00",
            deadline=jb.time.monotonic() + 60.0, outcomes=outcomes, stock_breaker_n=2, global_breaker_net_fails=10,
        )
        assert stopped is False and brk is False
        # 单股熔断验证：600999 仅发起前 2 次网络请求，其余 3 个接口零网络耗时快速熔断
        bad_net = [c for c in net_calls if c[0] == "600999.SH"]
        assert len(bad_net) == 2
        # 失败率口径诚实性验证：600999 的全部 5 个应拉接口均记入 fail 与 fetch_log(ok=0)，绝不漏计稀释失败率！
        ok_n = sum(1 for v in outcomes.values() if v)
        fail_n = sum(1 for v in outcomes.values() if not v)
        assert fail_n == 5
        assert ok_n == 8 * 4  # 8 只正常非银股 × 4 接口（bank_if_nh1 因 nh=0 正常跳过不计入）
        failed_db = dict(cache.conn.execute("select interface, error from fetch_log where code='600999' and run_date='20261222' and ok=0").fetchall())
        assert len(failed_db) == 5
        assert "CircuitBreaker:" in failed_db["fin_zcfzb"]
        # 3 线程拉取 + 主线程写库完整性校验
        assert cache.conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        cache.close()


def test_global_upstream_outage_circuit_breaker_stops_early_and_flags_stopped(tmp_path):
    cache = ed.EltCache(tmp_path / "eltdx.sqlite")
    client = ed.EltClient(interval=0.0, timeout=1.0, workers=2)
    call_cnt = 0
    lock = threading.Lock()

    def always_fail(ts_code: str, iface: str, mode: str = "", had_dividend: bool = False):
        nonlocal call_cnt
        with lock:
            call_cnt += 1
        raise RuntimeError("TransportError: connection refused")

    client.fetch_interface = always_fail  # type: ignore[method-assign]
    jobs = [ed.StockJob(f"601{i:03d}.SH", f"601{i:03d}", [("pepb_0", "inc_1m"), ("pepb_1", "inc_1m")]) for i in range(30)]
    outcomes = {}
    try:
        stopped, brk = ed.run_stock_jobs(
            cache, client, jobs, run_date="20261222", now="2026-12-22 16:35:00",
            deadline=jb.time.monotonic() + 60.0, outcomes=outcomes, stock_breaker_n=2, global_breaker_net_fails=6,
        )
        # 连续网络失败达阈值后立即触发全局熔断并置 stopped=True（保证主程序返回 exit=4 告警，且不把 30 只全跑完）
        assert brk is True and stopped is True
        assert call_cnt < 20
        assert all(v is False for v in outcomes.values())
    finally:
        cache.close()


def test_local_index_bar_cache_skips_redundant_refetch(tmp_path, monkeypatch):
    cache_dir = tmp_path / "http"
    cache_dir.mkdir(parents=True)
    monkeypatch.setattr(jb, "HTTP_CACHE_DIR", cache_dir)
    monkeypatch.setattr(jb, "DISABLE_HTTP_CACHE", False)
    monkeypatch.setattr(jb, "today_d8", lambda: "20261222")

    hs_doc = {"name": "沪深300", "dates": [f"2023-01-01"] * 799 + ["2026-12-22"], "closes": [3900.0] * 800, "amounts": [1e11] * 800, "source": "eltdx"}
    (cache_dir / "hs300_eltdx_20261222.json").write_text(json.dumps(hs_doc), encoding="utf-8")
    monkeypatch.setattr(jb, "_fetch_eltdx_index_kline", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("should hit local bar cache")))
    got = jb.fetch_hs300("20261222")
    assert got["dates"][-1] == "2026-12-22"
