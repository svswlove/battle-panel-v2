# -*- coding: utf-8 -*-
"""外盘分时代理（global_indices.py + /api/p/intraday/global-indices）单元测试（全 mock 网络）。"""
from __future__ import annotations

import json
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.arch_guard import scan_plugin_source  # noqa: E402
from app.plugins.intraday import backend, global_indices  # noqa: E402

TZ_BJT = timezone(timedelta(hours=8))
PLUGIN_DIR = Path(__file__).resolve().parents[1]


def _ts(date_str: str, hhmm: str) -> int:
    dt = datetime.strptime(f"{date_str} {hhmm}", "%Y-%m-%d %H:%M").replace(tzinfo=TZ_BJT)
    return int(dt.timestamp())


def _yahoo_json(
    sym: str,
    pre: float,
    bars: List[Tuple[int, float]],
    *,
    sess_start: int | None = None,
    sess_end: int | None = None,
    previous_close: float | None = None,
) -> str:
    s0 = sess_start if sess_start is not None else bars[0][0]
    s1 = sess_end if sess_end is not None else bars[-1][0]
    meta: Dict[str, Any] = {
        "symbol": sym,
        "regularMarketPrice": bars[-1][1],
        "chartPreviousClose": pre,
        "tradingPeriods": [[{"start": s0, "end": s1}]],
    }
    if previous_close is not None:
        meta["previousClose"] = previous_close
    doc = {
        "chart": {
            "result": [{
                "meta": meta,
                "timestamp": [b[0] for b in bars],
                "indicators": {"quote": [{"close": [b[1] for b in bars]}]},
            }],
            "error": None,
        }
    }
    return json.dumps(doc)


def _sample_yahoo_map() -> Dict[str, str]:
    # 亚盘目标日 2026-12-11
    n225_bars = [(_ts("2026-12-11", f"{8 + m // 60:02d}:{m % 60:02d}"), 40000.0 + m)
                 for m in range(0, 151)] + [
                     (_ts("2026-12-11", f"{11 + (30 + m) // 60:02d}:{(30 + m) % 60:02d}"), 40200.0 + m)
                     for m in range(0, 181)
                 ]
    ks11_bars = [(_ts("2026-12-11", f"{8 + m // 60:02d}:{m % 60:02d}"), 2500.0 + m * 0.1)
                 for m in range(0, 361)]
    # NQ=F 含前日与当日 08:00-15:00 BJT
    nq_bars = [(_ts("2026-12-10", "10:00"), 20000.0)] + [
        (_ts("2026-12-11", f"{8 + m // 60:02d}:{m % 60:02d}"), 21000.0 + m * 0.2)
        for m in range(0, 421)
    ]
    # 隔夜美股 2026-12-10 22:30 -> 2026-12-11 05:00 BJT (391 根)
    us_start = _ts("2026-12-10", "22:30")
    us_end = us_start + 390 * 60
    ixic_bars = [(us_start + i * 60, 20000.0 + i * 0.5) for i in range(391)]
    gspc_bars = [(us_start + i * 60, 6000.0 - i * 0.1) for i in range(391)]
    dji_bars = [(us_start + i * 60, 44000.0 + i * 1.0) for i in range(391)]

    return {
        "%5EN225": _yahoo_json("^N225", 40000.0, n225_bars,
                               sess_start=_ts("2026-12-11", "08:00"),
                               sess_end=_ts("2026-12-11", "14:30")),
        "%5EKS11": _yahoo_json("^KS11", 2500.0, ks11_bars,
                               sess_start=_ts("2026-12-11", "08:00"),
                               sess_end=_ts("2026-12-11", "14:00")),
        "NQ%3DF": _yahoo_json("NQ=F", 20000.0, nq_bars, previous_close=21000.0),
        "%5EIXIC": _yahoo_json("^IXIC", 20000.0, ixic_bars, sess_start=us_start, sess_end=us_end),
        "%5EGSPC": _yahoo_json("^GSPC", 6000.0, gspc_bars, sess_start=us_start, sess_end=us_end),
        "%5EDJI": _yahoo_json("^DJI", 44000.0, dji_bars, sess_start=us_start, sess_end=us_end),
    }


SINA_SAMPLE = "\n".join([
    'var hq_str_gb_ixic="纳斯达克,19800.0,-1.00,2026-12-11 05:00:00,-200.0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,20000.0";',
    'var hq_str_gb_inx="标普500,5940.0,-1.00,2026-12-11 05:00:00,-60.0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,6000.0";',
    'var hq_str_gb_dji="道琼斯,43560.0,-1.00,2026-12-11 05:00:00,-440.0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,44000.0";',
    'var hq_str_int_nikkei="日经指数,39600.0,-400.0,-1.00";',
    'var hq_str_znb_KOSPI="韩国KOSPI,2475.0,-25.0,-1.00,0,0,2026-12-11,14:00:00,2490.0,2500.0";',
    'var hq_str_hf_NQ="21105.0,,21104.0,21106.0,21200.0,20900.0,14:59:00,21000.0,20990.0,0,1,1,2026-12-11,纳指期货,0";',
])


def test_arch_guard_clean_for_global_indices() -> None:
    """global_indices.py / global_sources.py / backend.py 不得触发任何 R6_FORBIDDEN_QUOTE 或禁令字面量。"""
    for fname in ("global_indices.py", "global_sources.py", "backend.py"):
        src = (PLUGIN_DIR / fname).read_text(encoding="utf-8")
        hits = scan_plugin_source(src, f"app/plugins/intraday/{fname}", "intraday", declared_targets={"thermometer"})
        assert hits == set(), f"{fname} 命中架构门禁: {hits}"
        assert "urllib.request.urlopen" not in src


def test_asian_and_overnight_alignment_and_values() -> None:
    global_indices.clear_cache()
    ymap = _sample_yahoo_map()

    def fake_get(url: str, **kwargs: Any) -> Tuple[int, str]:
        for enc, body in ymap.items():
            if enc in url:
                return 200, body
        return 404, ""

    now = datetime(2026, 12, 11, 15, 5, tzinfo=TZ_BJT)
    res = global_indices.fetch_global_indices(http_get=fake_get, now=now)
    assert res["ok"] is True
    assert res["cached"] is False

    ab = res["asian_beijing"]
    assert ab["start"] == "08:00" and ab["end"] == "15:00"
    assert ab["a_share_start"] == "09:30" and ab["a_share_end"] == "15:00"
    assert len(ab["slots"]) == 421 and ab["slots"][0] == "08:00" and ab["slots"][-1] == "15:00"
    assert ab["date"] == "2026-12-11"

    n225 = ab["series"]["^N225"]
    assert n225["status"] == "ok" and n225["source"] == "yahoo"
    assert n225["points"][0] == {"t": "08:00", "pct": 0.0}
    # 14:30 -> 40380 / 40000 - 1 = +0.95%
    assert n225["points"][-1] == {"t": "14:30", "pct": 0.95}

    nq = ab["series"]["NQ=F"]
    assert nq["status"] == "ok"
    assert nq["points"][0] == {"t": "08:00", "pct": 0.0}
    # 15:00 (m=420) -> 21084 / 21000 - 1 = +0.40%
    assert nq["points"][-1] == {"t": "15:00", "pct": 0.4}
    assert len(nq["points"]) == 421

    ov = res["overnight_norm"]
    assert ov["slot_count"] == 241
    assert ov["progress_pct"][0] == 0.0 and ov["progress_pct"][-1] == 100.0
    ixic = ov["series"]["^IXIC"]
    assert len(ixic["pcts"]) == 241
    assert ixic["pcts"][0] == 0.0
    assert ixic["pcts"][-1] == pytest.approx((20195.0 / 20000.0 - 1.0) * 100.0, abs=1e-3)
    # 东京含午休折叠：^N225 归一化同样覆盖 0%..100% 全 241 格
    assert len(ov["series"]["^N225"]["pcts"]) == 241
    assert ov["series"]["^N225"]["pcts"][-1] == pytest.approx(0.95, abs=1e-3)


def test_mid_session_overnight_norm_does_not_stretch_to_100_pct() -> None:
    """盘中未收盘时只填到当前进度，后续槽位留 None（不拉伸到 100%）。"""
    global_indices.clear_cache()
    s0 = _ts("2026-12-11", "08:00")
    s1 = _ts("2026-12-11", "14:00")  # 360 min total
    # 仅走到 11:00 (50% 进度)
    half_bars = [(s0 + i * 60, 2500.0 + i * 0.2) for i in range(181)]
    raw = _yahoo_json("^KS11", 2500.0, half_bars, sess_start=s0, sess_end=s1)
    parsed = global_indices.parse_yahoo_chart("^KS11", raw)
    pcts = global_indices._resample_session_to_241(
        parsed["bars"], parsed["pre_close"], parsed["sess_start"], parsed["sess_end"], 0
    )
    assert pcts[0] == 0.0
    assert pcts[120] is not None
    assert all(v is None for v in pcts[122:]), "半场后未开盘槽位必须为 None"


def test_ttl_cache_30s_and_force_refresh() -> None:
    global_indices.clear_cache()
    ymap = _sample_yahoo_map()
    calls: List[str] = []
    lock = threading.Lock()
    clock = [1000.0]

    def fake_get(url: str, **kwargs: Any) -> Tuple[int, str]:
        with lock:
            calls.append(url)
        for enc, body in ymap.items():
            if enc in url:
                return 200, body
        return 404, ""

    r1 = global_indices.fetch_global_indices(http_get=fake_get, monotonic_now=lambda: clock[0])
    assert r1["cached"] is False
    n1 = len(calls)
    assert n1 == 6

    clock[0] = 1015.0  # 15s < 30s TTL -> 命中缓存，0 次外部请求
    r2 = global_indices.fetch_global_indices(http_get=fake_get, monotonic_now=lambda: clock[0])
    assert r2["cached"] is True
    assert len(calls) == n1

    # force=True 穿透缓存
    r3 = global_indices.fetch_global_indices(http_get=fake_get, force=True, monotonic_now=lambda: clock[0])
    assert r3["cached"] is False
    assert len(calls) == n1 * 2

    clock[0] = 1050.0  # > 30s TTL -> 自动重拉
    r4 = global_indices.fetch_global_indices(http_get=fake_get, monotonic_now=lambda: clock[0])
    assert r4["cached"] is False
    assert len(calls) == n1 * 3


def test_partial_failure_and_sina_fallback_isolation() -> None:
    """单标超时/失败自动降级 Sina 快照，不拖垮其它标的；全挂标 error。"""
    global_indices.clear_cache()
    ymap = _sample_yahoo_map()

    def fake_get(url: str, **kwargs: Any) -> Tuple[int, str]:
        if "hq.sinajs.cn" in url:
            assert kwargs.get("use_proxy") is False
            assert kwargs.get("headers", {}).get("Referer") == "https://finance.sina.com.cn/"
            return 200, SINA_SAMPLE
        if "%5EN225" in url:
            raise TimeoutError("yahoo N225 timed out")
        if "%5EDJI" in url:
            return 503, "unavailable"
        for enc, body in ymap.items():
            if enc in url:
                return 200, body
        return 404, ""

    res = global_indices.fetch_global_indices(http_get=fake_get)
    assert res["ok"] is True
    n225 = res["asian_beijing"]["series"]["^N225"]
    assert n225["status"] == "stale"
    assert n225["source"] == "sina"
    assert n225["snapshot_only"] is True
    assert n225["last_pct"] == -1.0
    assert n225["points"] == []

    dji = res["overnight_norm"]["series"]["^DJI"]
    assert dji["status"] == "stale" and dji["source"] == "sina"
    assert dji["last_pct"] == -1.0

    # 其余标的照常 ok
    assert res["asian_beijing"]["series"]["^KS11"]["status"] == "ok"
    assert res["asian_beijing"]["series"]["NQ=F"]["status"] == "ok"
    assert res["overnight_norm"]["series"]["^IXIC"]["status"] == "ok"

    # 若 Sina 也挂了，仅该标 error，整接口仍 ok=True
    global_indices.clear_cache()

    def fake_no_sina(url: str, **kwargs: Any) -> Tuple[int, str]:
        if "hq.sinajs.cn" in url:
            return 502, "bad gateway"
        if "%5EN225" in url:
            raise TimeoutError("boom")
        for enc, body in ymap.items():
            if enc in url:
                return 200, body
        return 404, ""

    res2 = global_indices.fetch_global_indices(http_get=fake_no_sina)
    assert res2["ok"] is True
    assert res2["asian_beijing"]["series"]["^N225"]["status"] == "error"
    assert res2["asian_beijing"]["series"]["^KS11"]["status"] == "ok"


def test_backend_route_uses_ctx_quotes_http_get_text() -> None:
    global_indices.clear_cache()
    ymap = _sample_yahoo_map()

    class _StubQuotes:
        def http_get_text(self, url: str, **kwargs: Any) -> Tuple[int, str]:
            for enc, body in ymap.items():
                if enc in url:
                    return 200, body
            return 200, SINA_SAMPLE

    class _StubCtx:
        quotes = _StubQuotes()
        manifest = type("M", (), {"panel_read": ("amv_live_sector_track",)})()

    app = FastAPI()
    app.include_router(backend.register(_StubCtx()), prefix="/api/p/intraday")
    resp = TestClient(app).get("/api/p/intraday/global-indices")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["asian_beijing"]["series"]["NQ=F"]["last_pct"] == 0.4


def _tencent_us_sample(qcode: str, pre: float, last: float) -> str:
    rows = [f"{9 + (30 + i) // 60:02d}{(30 + i) % 60:02d} {pre + (last - pre) * i / 390.0:.2f} 100" for i in range(391)]
    return json.dumps({
        "code": 0,
        "data": {
            qcode: {
                "data": {"date": "20261210", "data": rows},
                "qt": {qcode: ["200", qcode, qcode, f"{last:.2f}", f"{pre:.2f}"]},
            }
        },
    })


def test_domestic_primary_eltdx_tencent_and_sina_realtime_stitch() -> None:
    """国内主源优先：eltdx 7727 直供美股 + A_IXIC 盘前清零自动切腾讯 + 新浪 0 秒实时缝合 NQ=F。"""
    global_indices.clear_cache()
    ymap = _sample_yahoo_map()
    # 模拟 Yahoo NQ=F 延迟 10 分钟只到 14:49，而新浪 hf_NQ 0 秒实时已到 14:59 (+0.5%)
    nq_delayed = [(_ts("2026-12-11", f"{8 + m // 60:02d}:{m % 60:02d}"), 21000.0 + m * 0.1) for m in range(0, 410)]
    ymap["NQ%3DF"] = _yahoo_json("NQ=F", 21000.0, nq_delayed, previous_close=21000.0)

    sina_live = "\n".join([
        'var hq_str_b_NKY="日经225指数,57564.39,-2249.65,-3.76,2:12 AM,14:12:00,2026-12-11,14:30:01,58816.42,59814.0391,58869.91,57559.83,0";',
        'var hq_str_b_KOSPI="韩国KOSPI指数,2550.0,50.0,2.00,2:27 AM,14:27:00,2026-12-11,14:30:00,2510.0,2500.0,2560.0,2505.0,0";',
        'var hq_str_hf_NQ="21105.0,,21104.0,21106.0,21200.0,20900.0,14:59:00,21000.0,20990.0,0,1,1,2026-12-11,纳指期货,0";',
    ])

    def fake_ex(codes: Tuple[str, ...]) -> Dict[str, Dict[str, Any]]:
        dji_pts = [{"t": f"{(22 + (30 + i) // 60) % 24:02d}:{(30 + i) % 60:02d}", "price": 50000.0 - i} for i in range(60)]
        spx_pts = [{"t": f"{(22 + (30 + i) // 60) % 24:02d}:{(30 + i) % 60:02d}", "price": 7000.0 + i * 0.5} for i in range(60)]
        return {
            "A_DJI": {"ok": True, "code": "A_DJI", "name": "道琼斯", "pre_close": 50000.0, "last_price": 49941.0, "points": dji_pts, "n_pts": 60},
            "A_SPX": {"ok": True, "code": "A_SPX", "name": "标普500", "pre_close": 7000.0, "last_price": 7029.5, "points": spx_pts, "n_pts": 60},
            "A_IXIC": {"ok": True, "code": "A_IXIC", "name": "纳斯达克", "pre_close": 23334.0, "last_price": 23334.0, "points": [{"t": "22:30", "price": 23334.0}], "n_pts": 1},
        }

    called_urls: List[str] = []

    def fake_http(url: str, **kwargs: Any) -> Tuple[int, str]:
        called_urls.append(url)
        if "hq.sinajs.cn" in url:
            assert kwargs.get("use_proxy") is False
            return 200, sina_live
        if "web.ifzq.gtimg.cn" in url and "us.IXIC" in url:
            assert kwargs.get("use_proxy") is False
            return 200, _tencent_us_sample("us.IXIC", 24000.0, 23400.0)
        for enc, body in ymap.items():
            if enc in url:
                return 200, body
        return 404, ""

    now = datetime(2026, 12, 11, 15, 0, tzinfo=TZ_BJT)
    res = global_indices.fetch_global_indices(http_get=fake_http, ex_fetch=fake_ex, prefer_domestic=True, now=now)
    assert res["ok"] is True
    # 美股三指数走国内主源（eltdx + tencent），零 Yahoo 美股请求
    assert not any("%5EDJI" in u or "%5EGSPC" in u or "%5EIXIC" in u for u in called_urls)
    assert res["overnight_norm"]["series"]["^DJI"]["source"] == "eltdx"
    assert res["overnight_norm"]["series"]["^GSPC"]["source"] == "eltdx"
    assert res["overnight_norm"]["series"]["^IXIC"]["source"] == "tencent"
    assert res["overnight_norm"]["series"]["^IXIC"]["last_pct"] == pytest.approx(-2.5, abs=1e-3)

    # NQ=F 已缝合新浪 0 秒实时 14:59 (+0.5%)
    nq = res["asian_beijing"]["series"]["NQ=F"]
    assert nq["source"] == "yahoo+sina"
    assert nq["asof"] == "14:59"
    assert nq["last_pct"] == 0.5
    assert nq["points"][-1] == {"t": "14:59", "pct": 0.5}

    # ^KS11 尾盘 14:00 截断已被新浪 b_KOSPI 14:30 (+2.0%) 补齐
    ks = res["asian_beijing"]["series"]["^KS11"]
    assert ks["source"] == "yahoo+sina"
    assert ks["points"][-1] == {"t": "14:30", "pct": 2.0}


def test_total_yahoo_outage_resilience_with_domestic_sources() -> None:
    """无代理 / Yahoo 全挂时，美股(eltdx/tencent)、日本(eltdx C_NQJP)、纳指期货(新浪实时滚动)仍全线可用。"""
    global_indices.clear_cache()

    sina_live = "\n".join([
        'var hq_str_b_NKY="日经225指数,57564.39,-2249.65,-3.76,2:12 AM,14:12:00,2026-12-11,14:30:01,58816.42,59814.0391,58869.91,57559.83,0";',
        'var hq_str_b_KOSPI="韩国KOSPI指数,5064.32,-286.77,-5.36,2:27 AM,14:27:00,2026-12-11,14:32:30,5139.76,5351.09,5192.66,5064.08,0";',
        'var hq_str_hf_NQ="21105.0,,21104.0,21106.0,21200.0,20900.0,10:15:00,21000.0,20990.0,0,1,1,2026-12-11,纳指期货,0";',
    ])

    def fake_ex(codes: Tuple[str, ...]) -> Dict[str, Dict[str, Any]]:
        jp_pts = [{"t": f"{8 + i // 60:02d}:{i % 60:02d}", "price": 2500.0 - i * 0.2} for i in range(120)]
        dji_pts = [{"t": f"{(22 + (30 + i) // 60) % 24:02d}:{(30 + i) % 60:02d}", "price": 50000.0 - i} for i in range(30)]
        return {
            "A_DJI": {"ok": True, "code": "A_DJI", "name": "道琼斯", "pre_close": 50000.0, "last_price": 49971.0, "points": dji_pts, "n_pts": 30},
            "C_NQJP": {"ok": True, "code": "C_NQJP", "name": "纳斯达克日本", "pre_close": 2500.0, "last_price": 2476.2, "points": jp_pts, "n_pts": 120},
        }

    def fake_no_yahoo(url: str, **kwargs: Any) -> Tuple[int, str]:
        if "query1.finance.yahoo.com" in url:
            raise TimeoutError("proxy disabled")
        if "hq.sinajs.cn" in url:
            return 200, sina_live
        if "web.ifzq.gtimg.cn" in url:
            if "us.IXIC" in url:
                return 200, _tencent_us_sample("us.IXIC", 24000.0, 23334.0)
            if "us.INX" in url:
                return 200, _tencent_us_sample("us.INX", 7258.0, 7046.0)
        return 404, ""

    now = datetime(2026, 12, 11, 10, 15, tzinfo=TZ_BJT)
    res = global_indices.fetch_global_indices(http_get=fake_no_yahoo, ex_fetch=fake_ex, prefer_domestic=True, now=now)
    assert res["ok"] is True
    assert res["overnight_norm"]["series"]["^DJI"]["status"] == "ok"
    assert res["overnight_norm"]["series"]["^IXIC"]["status"] == "ok"
    assert res["overnight_norm"]["series"]["^GSPC"]["status"] == "ok"
    assert res["asian_beijing"]["series"]["^N225"]["source"] == "eltdx"
    assert len(res["asian_beijing"]["series"]["^N225"]["points"]) == 120
    assert res["asian_beijing"]["series"]["NQ=F"]["source"] == "sina"
    assert res["asian_beijing"]["series"]["NQ=F"]["points"] == [{"t": "10:15", "pct": 0.5}]
    assert res["asian_beijing"]["series"]["^KS11"]["last_pct"] == pytest.approx(-5.359, abs=1e-2)


def test_postclose_disk_cache_swr_and_force_bypass() -> None:
    """盘后落盘命中、过期 SWR 立即返旧并后台刷新、force=True 强制穿透。"""
    global_indices.clear_cache()
    ymap = _sample_yahoo_map()
    disk: Dict[str, Any] = {}
    calls: List[str] = []
    bg_done = threading.Event()

    def fake_get(url: str, **kwargs: Any) -> Tuple[int, str]:
        calls.append(url)
        if len(calls) > 6:
            bg_done.set()
        for enc, body in ymap.items():
            if enc in url:
                return 200, body
        return 404, ""

    class _PostCloseCtx:
        trade_clock = type("TC", (), {"postclose": staticmethod(lambda: True)})()

        def cache_read(self, name: str) -> Dict[str, Any]:
            if name not in disk:
                raise FileNotFoundError(name)
            return disk[name]

        def cache_write(self, name: str, payload: Dict[str, Any]) -> None:
            disk[name] = payload

    ctx = _PostCloseCtx()
    clock = [2000.0]
    fri_night = datetime(2026, 12, 11, 20, 0, tzinfo=TZ_BJT)

    # 1) 冷启同步拉取并写盘
    r1 = global_indices.fetch_global_indices(
        ctx, http_get=fake_get, prefer_domestic=False, now=fri_night,
        monotonic_now=lambda: clock[0], allow_swr=True,
    )
    assert r1["ok"] is True and r1["cached"] is False
    assert global_indices.CACHE_DISK_NAME in disk
    assert len(calls) == 6

    # 2) 清内存模拟重启 → 命中盘后磁盘缓存（0 次外部请求）
    global_indices.clear_cache()
    r2 = global_indices.fetch_global_indices(
        ctx, http_get=fake_get, prefer_domestic=False, now=fri_night,
        monotonic_now=lambda: clock[0], allow_swr=True,
    )
    assert r2["cached"] is True
    assert len(calls) == 6

    # 3) 超过盘后 300s TTL 但在 24h 内 → SWR 立即返旧并后台刷新
    clock[0] = 2400.0
    r3 = global_indices.fetch_global_indices(
        ctx, http_get=fake_get, prefer_domestic=False, now=fri_night,
        monotonic_now=lambda: clock[0], allow_swr=True,
    )
    assert r3["cached"] is True
    assert bg_done.wait(timeout=5.0), "SWR 应在后台触发刷新"

    # 4) force=True 穿透缓存
    n_before = len(calls)
    r4 = global_indices.fetch_global_indices(
        ctx, http_get=fake_get, prefer_domestic=False, force=True, now=fri_night,
        monotonic_now=lambda: clock[0], allow_swr=True,
    )
    assert r4["cached"] is False
    assert len(calls) > n_before


def test_replay_global_indices_causal_truncation_and_cache() -> None:
    """回放态外盘历史分时：隔夜美股完整 + 亚盘严格截断 <= as_of_time + 内存/磁盘缓存零重复拉取。"""
    global_indices.clear_cache()
    calls: List[str] = []
    disk: Dict[str, Any] = {}

    # 构造 2026-12-09 (前日) + 2026-12-10 (回放日) 5m 序列
    n225_bars = [(_ts("2026-12-09", "14:25"), 39000.0)] + [
        (_ts("2026-12-10", f"{8 + (m // 60):02d}:{m % 60:02d}"), 39200.0 + m * 2.0)
        for m in range(0, 391, 5)
    ]
    ks11_bars = [(_ts("2026-12-09", "14:30"), 2500.0)] + [
        (_ts("2026-12-10", f"{8 + (m // 60):02d}:{m % 60:02d}"), 2510.0 + m * 0.2)
        for m in range(0, 391, 5)
    ]
    nq_bars = [(_ts("2026-12-10", "05:30"), 21000.0)] + [
        (_ts("2026-12-10", f"{8 + (m // 60):02d}:{m % 60:02d}"), 21100.0 + m * 0.5)
        for m in range(0, 421, 5)
    ]
    # 隔夜美股：2026-12-08 22:30..05:00（前前夜）+ 2026-12-09 22:30..2026-12-10 05:00（前夜）
    us_prev = [(_ts("2026-12-08", "22:30") + i * 300, 19800.0 + i) for i in range(0, 79)]
    us_night = [(_ts("2026-12-09", "22:30") + i * 300, 20000.0 + i * 2.0) for i in range(0, 79)]
    # 再掺入 2026-12-10 22:30 未来美股夜盘，验证绝不泄露！
    us_future = [(_ts("2026-12-10", "22:30") + i * 300, 25000.0) for i in range(0, 10)]

    by_enc = {
        "%5EN225": _yahoo_json("^N225", 39000.0, n225_bars),
        "%5EKS11": _yahoo_json("^KS11", 2500.0, ks11_bars),
        "NQ%3DF": _yahoo_json("NQ=F", 21000.0, nq_bars),
        "%5EIXIC": _yahoo_json("^IXIC", 19800.0, us_prev + us_night + us_future),
        "%5EGSPC": _yahoo_json("^GSPC", 5900.0, us_prev + us_night + us_future),
        "%5EDJI": _yahoo_json("^DJI", 43000.0, us_prev + us_night + us_future),
    }

    def fake_get(url: str, **kwargs: Any) -> Tuple[int, str]:
        calls.append(url)
        for enc, payload in by_enc.items():
            if enc in url:
                return 200, payload
        return 404, ""

    class _Ctx:
        class quotes:  # noqa: N801
            http_get_text = staticmethod(fake_get)
            global_ex_kline = None

        @staticmethod
        def cache_read(name: str) -> Any:
            return disk.get(name)

        @staticmethod
        def cache_write(name: str, payload: Any) -> None:
            disk[name] = payload

    # 1) 预热 20261210
    pre_res = global_indices.preload_replay_global_indices("20261210", ctx=_Ctx())
    assert pre_res["ok"] is True and pre_res["symbols_ok"] == 6
    assert len(calls) == 6
    assert (global_indices.REPLAY_DISK_PREFIX + "20261210") in disk

    # 2) 回放 10:30：亚盘严格截断 <= 10:30，零重复网络请求；隔夜美股不含 2026-12-10 22:30 未来点
    doc_1030 = global_indices.fetch_replay_global_indices(_Ctx(), "20261210", "10:30:00")
    assert len(calls) == 6
    assert doc_1030["ok"] is True and doc_1030["replay"] is True
    n225_pts = doc_1030["asian_beijing"]["series"]["^N225"]["points"]
    assert n225_pts and all(p["t"] <= "10:30" for p in n225_pts)
    assert n225_pts[-1]["t"] == "10:30"
    assert doc_1030["asian_beijing"]["series"]["^N225"]["last_price"] == 39500.0
    ixic_1030 = doc_1030["overnight_norm"]["series"]["^IXIC"]
    assert ixic_1030["status"] == "ok" and ixic_1030["last_price"] < 21000.0  # 绝非 25000 未来夜盘

    # 3) 推进到 14:00：从缓存 O(1) 切片，露出午后走势且 last_price 推进
    doc_1400 = global_indices.fetch_replay_global_indices(_Ctx(), "20261210", "14:00:00")
    assert len(calls) == 6
    n225_1400 = doc_1400["asian_beijing"]["series"]["^N225"]
    assert n225_1400["points"][-1]["t"] == "14:00"
    assert n225_1400["last_price"] > doc_1030["asian_beijing"]["series"]["^N225"]["last_price"]


def test_replay_global_indices_old_date_daily_fallback() -> None:
    """超过分钟保留窗口的早期日期：5m 返回 422 时降级为日线快照，绝不造假分时曲线且盘中不泄露亚盘收盘。"""
    global_indices.clear_cache()

    daily_bars = [
        (_ts("2026-09-14", "15:00"), 38000.0),
        (_ts("2026-09-15", "15:00"), 38380.0),
        (_ts("2026-09-16", "15:00"), 39000.0),
    ]

    def fake_get(url: str, **kwargs: Any) -> Tuple[int, str]:
        if "interval=5m" in url:
            return 422, '{"chart":{"result":null,"error":{"code":"Unprocessable Entity"}}}'
        if "interval=1d" in url:
            return 200, _yahoo_json("^N225", 38000.0, daily_bars)
        return 404, ""

    doc_am = global_indices.fetch_replay_global_indices(None, "20260916", "10:30:00", http_get=fake_get)
    assert doc_am["ok"] is True
    n225_am = doc_am["asian_beijing"]["series"]["^N225"]
    assert n225_am["snapshot_only"] is True and n225_am["points"] == []
    assert n225_am["last_pct"] is None  # 盘中绝不泄露当日亚盘收盘
    ixic_am = doc_am["overnight_norm"]["series"]["^IXIC"]
    assert ixic_am["snapshot_only"] is True and all(v is None for v in ixic_am["pcts"])
    assert ixic_am["last_pct"] == 1.0  # 38380 / 38000 - 1 = +1.0%（隔夜美股已收盘可见）

    doc_close = global_indices.fetch_replay_global_indices(None, "20260916", "15:00:00", http_get=fake_get)
    n225_close = doc_close["asian_beijing"]["series"]["^N225"]
    assert n225_close["snapshot_only"] is True and n225_close["points"] == []
    assert n225_close["last_pct"] is not None  # 15:00 收盘后展示日线涨跌幅


def test_replay_route_unblocked_and_hook_registered() -> None:
    """GET /global-indices 在回放态不再硬封禁，且 register(ctx) 注册预热钩子。"""
    global_indices.clear_cache()
    hooks: Dict[str, Any] = {}
    n225_bars = [(_ts("2026-12-09", "14:25"), 39000.0), (_ts("2026-12-10", "09:30"), 39390.0)]

    def fake_get(url: str, **kwargs: Any) -> Tuple[int, str]:
        return 200, _yahoo_json("^N225", 39000.0, n225_bars)

    class _SimCtx:
        mode = "replay"
        as_of_date = "20261210"
        as_of_time = "10:00:00"

    class _Ctx:
        class quotes:  # noqa: N801
            http_get_text = staticmethod(fake_get)
            global_ex_kline = None

        class sim:  # noqa: N801
            @staticmethod
            def is_replay() -> bool:
                return True

            @staticmethod
            def current() -> Any:
                return _SimCtx()

        @staticmethod
        def register_hook(name: str, fn: Any) -> None:
            hooks[name] = fn

    app = FastAPI()
    app.include_router(backend.register(_Ctx()))
    assert "intraday.preload_replay_global_indices" in hooks

    client = TestClient(app)
    resp = client.get("/global-indices")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["replay"] is True and not body.get("sim_sealed")
    assert body["asian_beijing"]["series"]["^N225"]["last_pct"] == 1.0

