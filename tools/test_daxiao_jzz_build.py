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
from tools.daxiao import event_probe as ep  # noqa: E402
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


def test_event_probe_finance_t0_hit_restatement_30d_baseline_and_pepb_wakeup(tmp_path):
    cache = ed.EltCache(tmp_path / "eltdx.sqlite")
    client = ed.EltClient(interval=0.0, timeout=1.0, workers=1)
    fetched = []
    client.fetch_interface = lambda ts, iface, mode="", had_dividend=False: (  # type: ignore[method-assign]
        fetched.append((ts, iface, mode))
        or (
            ([("2027-01-05", 18.0, 1500.0)], None) if iface.startswith("pepb_")
            else ([("2026-12-31", {"T039": 100.0})], (1 if ts.startswith("600036") else 0)) if iface.startswith("fin_")
            else ({"rq": "2026-12-31", "core_tier1": 14.5, "capital": 18.2, "npl": 0.93, "coverage": 392.0}, None)
        )
    )
    try:
        for c6, nh in (("600519", 0), ("600036", 1), ("300750", 0)):
            _seed_pepb_history(cache, c6, "0", n=300, last_day="2027-01-04", fetched_at="2027-01-04 16:35:00")
            _seed_pepb_history(cache, c6, "1", n=300, last_day="2027-01-04", fetched_at="2027-01-04 16:35:00")
            cache.put_dividend(c6, [{"rq": "2026-06-30", "announce": "2026-08-20", "plan": "10派10元", "eps": 1.5,
                                     "roe": 15.0, "payout": 40.0, "ex_date": "2026-09-20", "pay_date": "2026-09-20",
                                     "status": "实施方案", "raw": "{}"}], "2026-12-25 16:35:00")
            cache.conn.execute("insert or replace into fetch_log values(?,?,?,?,1,null)", (c6, "dividend", "20261225", "2026-12-25 16:35:00"))
            for rt in ("zcfzb", "lyb", "xjllb"):
                cache.put_finance(c6, rt, [("2026-09-30", {"T039": 90.0})], nh, "2026-12-25 16:35:00")
                cache.conn.execute("insert or replace into fetch_log values(?,?,?,?,1,null)", (c6, f"fin_{rt}", "20261225", "2026-12-25 16:35:00"))
            if nh == 1:
                cache.put_bank(c6, "2026-09-30", {"core_tier1": 14.39, "capital": 18.0, "npl": 0.94, "coverage": 391.0}, "2026-12-25 16:35:00")
                cache.conn.execute("insert or replace into fetch_log values(?,?,?,?,1,null)", (c6, "bank", "20261225", "2026-12-25 16:35:00"))
        cache.conn.commit()

        # 2027-01-05（距上次同步 11 天 < 24~30d 保底）：600519 新披露年报，600036 同日披露会计更正，300750 无事件应完全跳过
        fin_probe = ep.FinProbeResult(
            ok=True,
            signals={
                "600519": ep.FinSignal(max_rq="2026-12-31", max_update="2027-01-05"),
                "600036": ep.FinSignal(max_rq="2026-09-30", max_update="2027-01-05"),
            },
        )
        div_probe = ep.DivProbeResult(ok=True, events={}, corp_ex_dates={})
        pool = ["600519.SH", "600036.SH", "300750.SZ"]
        univ = {ts: {"pb": 2.5} for ts in pool}
        by_c6 = {ts.split(".")[0]: ts for ts in pool}
        outcomes = {}
        ed.sync_pool_and_todo(
            cache, client, pool=pool, todo=[], universe=univ, by_c6=by_c6,
            run_date="20270105", quote_iso="2027-01-05", now="2027-01-05 16:35:00",
            deadline=jb.time.monotonic() + 30.0, outcomes=outcomes, fin_probe=fin_probe, div_probe=div_probe,
        )
        by_ts = {}
        for ts, iface, _m in fetched:
            by_ts.setdefault(ts, set()).add(iface)
        assert "300750.SZ" not in by_ts  # 未命中探针且在 24~30d 保底期内 -> 0 请求
        assert {"fin_zcfzb", "fin_lyb", "fin_xjllb", "pepb_0", "pepb_1"}.issubset(by_ts["600519.SH"])
        assert {"fin_zcfzb", "fin_lyb", "fin_xjllb", "bank"}.issubset(by_ts["600036.SH"])

        # 次日（2027-01-06）：因 01-05 系下午 16:35 收盘链拉取（<22:00），为防 01-05 晚间 20:00 盘后同日修订漏刷，01-06 会做 1 次盘后确认补刷；
        # 补刷落盘后（2027-01-06 16:35），第三日（2027-01-07）及后续连续运行必须安静封口（False），绝不连日死循环！
        assert ep.finance_needs_sync(
            cache, "600036", "fin_lyb", "2027-01-06", "2026-09-30", run_date="20270106",
            probe=fin_probe, fallback_ttl_fn=ed.finance_ttl_days, cache_fresh_fn=ed.cache_fresh,
        ) == (True, "probe_hit")
        cache.log("600036", "fin_lyb", "20270106", True, None, fetched_at="2027-01-06 16:35:00")
        assert ep.finance_needs_sync(
            cache, "600036", "fin_lyb", "2027-01-07", "2026-09-30", run_date="20270107",
            probe=fin_probe, fallback_ttl_fn=ed.finance_ttl_days, cache_fresh_fn=ed.cache_fresh,
        ) == (False, "")
        # 若当日已是 22:15 晚间手工重跑（>=22:00），次日无需额外确认即直接跳过
        cache.log("600036", "fin_zcfzb", "20270105", True, None, fetched_at="2027-01-05 22:15:00")
        assert ep.finance_needs_sync(
            cache, "600036", "fin_zcfzb", "2027-01-06", "2026-09-30", run_date="20270106",
            probe=fin_probe, fallback_ttl_fn=ed.finance_ttl_days, cache_fresh_fn=ed.cache_fresh,
        ) == (False, "")

        # 超过 30 天保底周期后（2027-01-26，距 12-25 已 32 天 > 30d）：300750 即使无探针事件也必须触发 baseline_30d 对账
        assert ep.finance_needs_sync(
            cache, "300750", "fin_lyb", "2027-01-26", "2026-09-30", run_date="20270126",
            probe=fin_probe, fallback_ttl_fn=ed.finance_ttl_days, cache_fresh_fn=ed.cache_fresh,
        ) == (True, "baseline_30d")
    finally:
        cache.close()


def test_event_probe_dividend_new_plan_new_exdate_local_corp_action_and_anti_loop(tmp_path):
    import sqlite3
    tp_db = tmp_path / "track_pool.db"
    with sqlite3.connect(tp_db) as conn:
        conn.execute("create table corp_action(ts_code text, event_date integer, m real, c real, source text, updated_at text)")
        # 600282 特别分红（东财定期分红表不含，本地权息表已捕获）+ 600519 已有权息（相差 1 天不应误触发）
        conn.executemany(
            "insert into corp_action values(?,?,?,?,?,?)",
            [
                ("600282.SH", 20261224, 1.0, 0.06, "gbbq", "20261221 19:00:00"),
                ("600519.SH", 20261215, 1.0, 2.38, "gbbq", "20261210 19:00:00"),
            ],
        )
        conn.commit()

    def fake_em_page(params, _timeout):
        assert params["reportName"] == "RPT_SHAREBONUS_DET"
        return {
            "code": 0,
            "result": {
                "pages": 1,
                "data": [
                    # 600036：已有中期预案（ex_date=None），今日新增除权除息日
                    {"SECURITY_CODE": "600036", "REPORT_DATE": "2026-06-30 00:00:00", "PLAN_NOTICE_DATE": "2026-11-20 00:00:00",
                     "NOTICE_DATE": "2026-12-22 00:00:00", "EX_DIVIDEND_DATE": "2026-12-30 00:00:00",
                     "ASSIGN_PROGRESS": "实施分配", "IMPL_PLAN_PROFILE": "10派10.43元(含税)", "PRETAX_BONUS_RMB": 10.43},
                    # 000858：全新三季报现金分红预案
                    {"SECURITY_CODE": "000858", "REPORT_DATE": "2026-09-30 00:00:00", "PLAN_NOTICE_DATE": "2026-12-22 00:00:00",
                     "NOTICE_DATE": "2026-12-22 00:00:00", "EX_DIVIDEND_DATE": None,
                     "ASSIGN_PROGRESS": "董事会决议通过", "IMPL_PLAN_PROFILE": "10派25.00元(含税)", "PRETAX_BONUS_RMB": 25.0},
                    # 600100：0 分红股的不分配/停止实施记录，不应死循环重拉
                    {"SECURITY_CODE": "600100", "REPORT_DATE": "2026-09-30 00:00:00", "PLAN_NOTICE_DATE": "2026-12-10 00:00:00",
                     "NOTICE_DATE": "2026-12-10 00:00:00", "EX_DIVIDEND_DATE": None,
                     "ASSIGN_PROGRESS": "停止实施", "IMPL_PLAN_PROFILE": "不分配不转增", "PRETAX_BONUS_RMB": 0},
                ],
            },
        }

    probe = ep.probe_dividends("2026-12-22", cache_dir=tmp_path / "http", db_path=tp_db, force=True, fetch_page_fn=fake_em_page)
    assert probe.ok is True

    cache = ed.EltCache(tmp_path / "eltdx.sqlite")
    try:
        # 播种至 2026-12-20（仅过 2 天，旧逻辑对 600036 待实施预案 5-7d 会高频轮询，对无事件票 10-14d 也会重拉）
        cache.put_dividend("600036", [{"rq": "2026-06-30", "announce": "2026-11-20", "plan": "每10股派10.43元",
                                       "eps": 2.9, "roe": 8.0, "payout": 35.0, "ex_date": None, "pay_date": None,
                                       "status": "董事会预案", "raw": "{}"}], "2026-12-20 16:35:00")
        cache.put_dividend("600900", [{"rq": "2026-06-30", "announce": "2026-10-30", "plan": "每10股派2.1元",
                                       "eps": 1.1, "roe": 10.0, "payout": 50.0, "ex_date": None, "pay_date": None,
                                       "status": "董事会预案", "raw": "{}"}], "2026-12-12 16:35:00")
        cache.put_dividend("000858", [{"rq": "2025-12-31", "announce": "2026-04-28", "plan": "每10股派46元",
                                       "eps": 7.8, "roe": 22.0, "payout": 60.0, "ex_date": "2026-07-05", "pay_date": "2026-07-05",
                                       "status": "实施方案", "raw": "{}"}], "2026-12-20 16:35:00")
        cache.put_dividend("600282", [{"rq": "2026-06-30", "announce": "2026-08-21", "plan": "每10股派1.072元",
                                       "eps": 0.21, "roe": 5.0, "payout": 50.0, "ex_date": "2026-09-15", "pay_date": "2026-09-16",
                                       "status": "实施方案", "raw": "{}"}], "2026-12-20 16:35:00")
        cache.put_dividend("600519", [{"rq": "2026-09-30", "announce": "2026-11-09", "plan": "每10股派23.8元",
                                       "eps": 48.0, "roe": 24.0, "payout": 50.0, "ex_date": "2026-12-14", "pay_date": "2026-12-15",
                                       "status": "实施方案", "raw": "{}"}], "2026-12-20 16:35:00")
        for c6, dt in (("600036", "2026-12-20"), ("600900", "2026-12-12"), ("000858", "2026-12-20"),
                       ("600282", "2026-12-20"), ("600519", "2026-12-20"), ("600100", "2026-12-20")):
            cache.conn.execute("insert into fetch_log values(?,?,?,?,1,null)", (c6, "dividend", dt.replace("-", ""), f"{dt} 16:35:00"))
        cache.conn.commit()

        codes = ["600036.SH", "600900.SH", "000858.SZ", "600282.SH", "600519.SH", "600100.SH"]
        jobs = ed.build_div_jobs(cache, codes, "2026-12-22", full=False, run_date="20261222", div_probe=probe)
        due_c6 = {j.code6 for j in jobs}
        # 600036(新除息日)、000858(新预案)、600282(本地corp_action特别分红) 精准命中；
        # 600900(待除息但过10天仍无新公告)、600519(股权登记日12-14与除息日12-15差1天已对齐)、600100(不分配) 全部安静跳过！
        assert due_c6 == {"600036", "000858", "600282"}

        # 非季末 rq（如通达信把三季报特别分红记为 rq='2026-11-12', announce='2026-11-12'，东财记为 REPORT_DATE='2026-09-30', PLAN_NOTICE_DATE='2026-11-12'）：
        # 连续多日运行不应因 rq 键名差异而死循环重拉
        cache.put_dividend("300750", [{"rq": "2026-11-12", "announce": "2026-11-12", "plan": "每10股派12.3元",
                                       "eps": 11.0, "roe": 20.0, "payout": 15.0, "ex_date": "2026-12-10", "pay_date": "2026-12-11",
                                       "status": "实施方案", "raw": "{}"}], "2026-12-15 16:35:00")
        cache.log("300750", "dividend", "20261215", True, None, fetched_at="2026-12-15 16:35:00")
        nq_probe = ep.DivProbeResult(
            ok=True,
            events={"300750": [ep.DivEvent(rq="2026-09-30", notice_date="2026-12-05", plan_notice_date="2026-11-12", ex_date="2026-12-11", has_cash=True)]},
            corp_ex_dates={"300750": ["2026-12-11"]},
        )
        assert ed.build_div_jobs(cache, ["300750.SZ"], "2026-12-22", full=False, run_date="20261222", div_probe=nq_probe) == []
        assert ed.build_div_jobs(cache, ["300750.SZ"], "2026-12-23", full=False, run_date="20261223", div_probe=nq_probe) == []
    finally:
        cache.close()


def test_event_probe_empty_9201_peak_scoped_fallback_and_outage_degradation(tmp_path):
    # 1. 东财 code=9201 空集语义应视为 ok=True, 0 条更新（绝不误判为接口故障）
    p_empty = ep.probe_finance("2026-12-22", force=True, fetch_page_fn=lambda _p, _t: {"code": 9201, "message": "返回数据为空", "result": None})
    assert p_empty.ok is True and p_empty.rows == 0 and p_empty.signals == {}

    # 2. 披露最高峰日（如 4 月末全市场 pages=27 > MAX_MARKET_PAGES=6）：自动切换目标池 SECURITY_CODE in (...) 分块防截断
    seen_filters = []

    def peak_page_fn(params, _timeout):
        seen_filters.append(params["filter"])
        if "SECURITY_CODE in" not in params["filter"]:
            return {"code": 0, "result": {"pages": 27, "data": [{"SECURITY_CODE": "999999", "REPORTDATE": "2026-03-31", "UPDATE_DATE": "2026-04-29"}]}}
        return {"code": 0, "result": {"pages": 1, "data": [{"SECURITY_CODE": "600519", "REPORTDATE": "2026-03-31", "UPDATE_DATE": "2026-04-29"}]}}

    p_peak = ep.probe_finance("2026-04-29", scope_codes=["600519.SH", "600036.SH"], force=True, fetch_page_fn=peak_page_fn)
    assert p_peak.ok is True and "600519" in p_peak.signals and len(seen_filters) == 2

    # 若未传 scope_codes 且全市场超出 6 页：拒绝静默截断，返回 ok=False 交由分档 TTL 兜底
    p_unscoped = ep.probe_finance("2026-04-29", scope_codes=None, force=True, fetch_page_fn=peak_page_fn)
    assert p_unscoped.ok is False

    # 3. 探针网络超时或字段变更（code=9501）时：自动安全降级至披露期分档 TTL（4 月披露期 3~5d 触发刷新，绝不漏财报）
    p_err = ep.probe_finance("2027-04-10", scope_codes=["600519"], force=True, fetch_page_fn=lambda _p, _t: {"code": 9501, "message": "schema changed"})
    assert p_err.ok is False
    cache = ed.EltCache(tmp_path / "fallback.sqlite")
    try:
        cache.put_finance("600519", "lyb", [("2026-12-31", {"T039": 1.0})], 0, "2027-04-01 16:35:00")
        cache.conn.execute("insert into fetch_log values('600519','fin_lyb','20270401','2027-04-01 16:35:00',1,null)")
        cache.conn.commit()
        # 4 月一季报窗口已过 9 天：若探针 ok 且无事件本可跳过到 24~30d，但探针失败时自动回退 3~5d 分档 TTL 立即触发重拉！
        assert ep.finance_needs_sync(
            cache, "600519", "fin_lyb", "2027-04-10", "2026-12-31", run_date="20270410",
            probe=p_err, fallback_ttl_fn=ed.finance_ttl_days, cache_fresh_fn=ed.cache_fresh,
        ) == (True, "fallback_ttl")

        # 4. 分红探针失败时同样自动降级回 dividend_ttl_days（待实施预案 5~7d TTL 过期立即重拉）
        pending = [{"rq": "2026-12-31", "plan": "10派15元", "ex_date": None}]
        cache.put_dividend("600036", [{"rq": "2026-12-31", "announce": "2027-03-25", "plan": "10派15元", "eps": 5.0,
                                       "roe": 12.0, "payout": 30.0, "ex_date": None, "pay_date": None, "status": "预案", "raw": "{}"}], "2027-04-01 16:35:00")
        cache.log("600036", "dividend", "20270401", True, None, fetched_at="2027-04-01 16:35:00")
        div_err = ep.DivProbeResult(ok=False, error="timeout")
        assert ep.dividend_needs_sync(
            cache, "600036", "2027-04-10", pending, run_date="20270410",
            probe=div_err, fallback_ttl_fn=ed.dividend_ttl_days, cache_fresh_fn=ed.cache_fresh,
        ) == (True, "fallback_ttl")
    finally:
        cache.close()

    # 5. 探针本地缓存隔离性校验：分块子集缓存可复用子集、超集必须重拉、更宽 lookback(cutoff) 或 force(--no-cache) 必须穿透
    cdir = tmp_path / "probe_cache"
    cdir.mkdir()
    calls = 0

    def counting_peak_fn(params, _t):
        nonlocal calls
        calls += 1
        if "SECURITY_CODE in" not in params["filter"]:
            return {"code": 0, "result": {"pages": 1, "count": 4000, "data": []}}  # count=4000 反推 8 页 > 6 页，防 pages 缺失截断
        return {"code": 0, "result": {"pages": 1, "count": 1, "data": [{"SECURITY_CODE": "600519", "REPORTDATE": "2026-03-31", "UPDATE_DATE": "2026-04-30"}]}}

    r1 = ep.probe_finance("2026-04-29", cache_dir=cdir, scope_codes=["600519", "600036"], lookback_days=35, fetch_page_fn=counting_peak_fn)
    assert r1.ok is True and not r1.cached and calls == 2 and r1.signals["600519"].max_update == "2026-04-29"  # T+1 公告日钳制至 ref_d10
    # 子集请求命中缓存（0 网络请求）
    r2 = ep.probe_finance("2026-04-29", cache_dir=cdir, scope_codes=["600519"], lookback_days=35, fetch_page_fn=counting_peak_fn)
    assert r2.ok is True and r2.cached is True and calls == 2
    # 超集请求（新增 000858 不在原缓存 scope 内）必须穿透重拉
    r3 = ep.probe_finance("2026-04-29", cache_dir=cdir, scope_codes=["600519", "600036", "000858"], lookback_days=35, fetch_page_fn=counting_peak_fn)
    assert r3.ok is True and r3.cached is False and calls == 4
    # 更宽回看窗（lookback_days=60 -> cutoff 更早）必须穿透重拉
    r4 = ep.probe_finance("2026-04-29", cache_dir=cdir, scope_codes=["600519"], lookback_days=60, fetch_page_fn=counting_peak_fn)
    assert r4.ok is True and r4.cached is False and calls == 6
    # force=True（对应 --no-cache）必须强制穿透
    r5 = ep.probe_finance("2026-04-29", cache_dir=cdir, scope_codes=["600519"], lookback_days=60, force=True, fetch_page_fn=counting_peak_fn)
    assert r5.ok is True and r5.cached is False and calls == 8
