# -*- coding: utf-8 -*-
"""V4 K 线插件外盘原生支持回归测试（后端全端点 + 回放封存 + 翻页 + 前端 Node ESM）。"""
from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
for p in (str(ROOT), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.plugins.kline import backend, global_bars, root_routes  # noqa: E402
from test_kline_compat import _FakeQuotes, _dbars_span, _mk_ctx  # noqa: E402


_SPECS: Dict[str, Dict[str, Any]] = {
    "^IXIC": {"code": "^IXIC", "market": 12, "ex_code": "A_IXIC", "fallbacks": (), "name": "纳斯达克", "decimals": 2},
    "^GSPC": {"code": "^GSPC", "market": 12, "ex_code": "A_SPX", "fallbacks": (), "name": "标普500", "decimals": 2},
    "^DJI": {"code": "^DJI", "market": 12, "ex_code": "A_DJI", "fallbacks": (), "name": "道琼斯", "decimals": 2},
    "^N225": {"code": "^N225", "market": 12, "ex_code": "NK0Y", "fallbacks": ("C_NQJP",), "name": "日经225", "decimals": 2},
    "^KS11": {"code": "^KS11", "market": 12, "ex_code": "D_NQKR", "fallbacks": (), "name": "韩国KOSPI", "decimals": 2},
    "NQ=F": {"code": "NQ=F", "market": 12, "ex_code": "A_NDX", "fallbacks": (), "name": "纳指期货", "decimals": 2},
}


def _gen_daily_bars(n: int = 800, start_day: date = date(2023, 1, 2), base: float = 18000.0) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    cur = start_day
    i = 0
    while len(out) < n:
        if cur.weekday() < 5:
            c = round(base + i * 3.5 + ((i % 7) - 3) * 12.0, 2)
            out.append({
                "t": cur.strftime("%Y%m%d"),
                "o": round(c - 15.0, 2),
                "h": round(c + 35.0, 2),
                "l": round(c - 30.0, 2),
                "c": c,
                "v": 120000.0 + i * 50.0,
                "amount": 0.0,
            })
            i += 1
        cur += timedelta(days=1)
    return out


def _gen_minute_bars(n: int = 240, step_min: int = 15, base: float = 18500.0) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    cur = datetime(2026, 12, 1, 22, 30)
    for i in range(n):
        c = round(base + i * 1.25, 2)
        out.append({
            "t": cur.strftime("%Y%m%d %H:%M"),
            "o": round(c - 4.0, 2),
            "h": round(c + 6.0, 2),
            "l": round(c - 5.0, 2),
            "c": c,
            "v": 1000.0 + i,
            "amount": 0.0,
        })
        cur += timedelta(minutes=step_min)
    return out


def _overnight_slots(start_h: int = 22, start_m: int = 30, count: int = 390) -> List[str]:
    slots: List[str] = []
    total = start_h * 60 + start_m
    for i in range(count):
        m = (total + i) % (24 * 60)
        slots.append(f"{m // 60:02d}:{m % 60:02d}")
    return slots


class _GlobalFakeQuotes(_FakeQuotes):
    """在 A 股 _FakeQuotes 基础上叠加 4 个外盘扩展行情方法。"""

    def __init__(self, *, daily_count: int = 800, a_daily: Optional[List[Any]] = None) -> None:
        super().__init__(daily=a_daily or _dbars_span(180))
        self._g_daily = _gen_daily_bars(daily_count)
        self.kline_calls: List[Dict[str, Any]] = []
        self.intraday_calls: List[Dict[str, Any]] = []
        self.quote_calls: List[List[str]] = []

    def resolve_global_index(self, code: str) -> Optional[Dict[str, Any]]:
        s = str(code or "").strip().replace("%5E", "^").replace("%5e", "^").replace("%3D", "=").replace("%3d", "=").upper()
        hit = _SPECS.get(s)
        return dict(hit) if hit else None

    def global_ex_kline(self, code: str, *, period: str = "d", count: int = 240, start: int = 0) -> Dict[str, Any]:
        spec = self.resolve_global_index(code)
        assert spec is not None
        self.kline_calls.append({"code": spec["code"], "period": period, "count": count, "start": start})
        if period in ("d", "w"):
            series = self._g_daily
        else:
            step = {"m1": 1, "m5": 5, "m15": 15, "m30": 30, "m60": 60}.get(period, 15)
            series = _gen_minute_bars(max(600, count + start + 20), step_min=step)
        end = len(series) - int(start)
        if end <= 0:
            bars: List[Dict[str, Any]] = []
        else:
            lo = max(0, end - int(count))
            bars = [dict(b) for b in series[lo:end]]
        return {
            "ok": bool(bars),
            "code": spec["code"],
            "ex_code": spec["ex_code"],
            "name": spec["name"],
            "period": period,
            "bars": bars,
        }

    def global_ex_intraday(self, code: str, *, query_date: Optional[str] = None) -> Dict[str, Any]:
        spec = self.resolve_global_index(code)
        assert spec is not None
        self.intraday_calls.append({"code": spec["code"], "query_date": query_date})
        slots = _overnight_slots(14, 55, 120) if spec["code"] == "^N225" else _overnight_slots(22, 30, 390)
        d8 = str(query_date or self._g_daily[-1]["t"]).replace("-", "")[:8]
        base = 39000.0 if spec["code"] == "^N225" else 20000.0
        pts = [
            {
                "t": hm,
                "close": round(base + idx * 0.5, 2),
                "avg": round(base + idx * 0.25, 2),
                "volume": 100.0 + idx,
                "amount": 0.0,
            }
            for idx, hm in enumerate(slots[:60])
        ]
        return {
            "ok": True,
            "code": spec["code"],
            "ex_code": spec["ex_code"],
            "name": spec["name"],
            "date": d8,
            "prev_close": base - 50.0,
            "last_price": pts[-1]["close"],
            "slots": slots,
            "points": pts,
        }

    def global_ex_quote(self, codes: Sequence[str]) -> Dict[str, Dict[str, Any]]:
        self.quote_calls.append(list(codes))
        out: Dict[str, Dict[str, Any]] = {}
        for c in codes:
            spec = self.resolve_global_index(c)
            if not spec:
                continue
            out[spec["code"]] = {
                "code": spec["code"],
                "ex_code": spec["ex_code"],
                "name": spec["name"],
                "price": 39250.5,
                "prev_close": 39000.0,
                "change_pct": 0.6423,
                "open": 39080.0,
                "high": 39310.0,
                "low": 38990.0,
                "asof": "2026-12-12",
                "source": "eltdx:ex",
            }
        return out


class _SimReplayStub:
    def __init__(self, active: bool) -> None:
        self._active = active

    def is_replay(self) -> bool:
        return self._active

    def effective_now(self) -> datetime:
        return datetime(2026, 6, 15, 10, 30, 0)

    def cache_scope(self, granularity: str = "stream") -> str:
        return f"replay:test:{granularity}" if self._active else "live"


class _TradeClockPostclose:
    def postclose(self) -> bool:
        return True

    def expected_data_date8(self) -> str:
        return "20261212"


def _make_client(tmp_path: Path, *, replay: bool = False, postclose: bool = False):
    global_bars.clear_global_cache()
    backend._sparks_cache.clear()
    root_routes._sparks_cache.clear()
    gq = _GlobalFakeQuotes()
    ctx = _mk_ctx(tmp_path, quotes=gq)
    ctx.sim = _SimReplayStub(replay)
    cache_writes: List[str] = []
    ctx.cache_read = lambda name: None
    ctx.cache_write = lambda name, doc: cache_writes.append(str(name))
    if postclose:
        ctx.trade_clock = _TradeClockPostclose()
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/kline")
    app.include_router(backend.register_root(ctx), prefix="/api")
    return TestClient(app), gq, ctx, cache_writes


def test_resolve_global_and_classifier(tmp_path: Path) -> None:
    _, gq, ctx, _ = _make_client(tmp_path)
    for code in ("^N225", "^KS11", "NQ=F", "^IXIC", "^GSPC", "^DJI", "%5EN225", "NQ%3DF", "^n225"):
        assert global_bars.is_global_kline_code(ctx, code), code
    for non_global in ("600519.SH", "000001.SZ", "885728.TI", "000300.SH", "NOT_A_CODE", ""):
        assert not global_bars.is_global_kline_code(ctx, non_global), non_global
    assert gq.kline_calls == []


def test_global_kline_all_7_periods_and_notice(tmp_path: Path) -> None:
    cli, _, _, _ = _make_client(tmp_path)
    for period in ("d", "w", "m60", "m30", "m15", "m5", "m1"):
        r = cli.get(f"/api/kline/{quote('NQ=F', safe='')}?period={period}&limit=240")
        assert r.status_code == 200, (period, r.text)
        body = r.json()
        assert body["code"] == "NQ=F"
        assert body["period"] == period
        assert body["stale"] is False
        assert body["global_index"] is True
        assert body["ex_code"] == "A_NDX"
        assert "eltdx 扩展行情 · 纳斯达克100(A_NDX)" == body["notice"]
        assert len(body["bars"]) == 240
        assert body["prev_close"] is not None
        assert body["asof"] is not None
        last = body["bars"][-1]
        assert last["chg"] is not None and last["amp"] is not None
        if period in ("d", "w"):
            assert last["yellow"] is not None and last["white"] is not None
        assert body["boards"]["industry"] == []

    r2 = cli.get(f"/api/kline/{quote('^N225', safe='')}?period=d&limit=120")
    assert r2.status_code == 200
    assert r2.json()["notice"] == "eltdx 扩展行情 · NK0Y"


def test_global_kline_before_paging_and_warmup(tmp_path: Path) -> None:
    cli, gq, _, _ = _make_client(tmp_path)
    # 首次拉取 240 根
    r1 = cli.get(f"/api/kline/{quote('^IXIC', safe='')}?period=d&limit=240")
    assert r1.status_code == 200
    b1 = r1.json()
    oldest1 = b1["bars"][0]["t"][:8]

    gq.kline_calls.clear()
    r2 = cli.get(f"/api/kline/{quote('^IXIC', safe='')}?period=d&limit=240&before={oldest1}")
    assert r2.status_code == 200, r2.text
    b2 = r2.json()
    assert len(b2["bars"]) == 240
    assert all(b["t"][:8] < oldest1 for b in b2["bars"])
    assert b2["has_more"] is True
    assert b2["next_before"] == b2["bars"][0]["t"][:8]
    # 翻页包含 113 根热身，因此首根黄线应已有值
    assert b2["bars"][0]["yellow"] is not None
    assert b2["bars"][-1]["yellow"] is not None
    starts = [c["start"] for c in gq.kline_calls]
    assert starts[:3] == [0, 240, 480], starts


def test_global_intraday_and_multi_and_no_unsafe_disk_cache(tmp_path: Path) -> None:
    cli, gq, _, cache_writes = _make_client(tmp_path, postclose=True)
    # 单日分时（root + plugin）
    for url in (
        f"/api/intraday/{quote('^IXIC', safe='')}",
        f"/api/p/kline/intraday/{quote('^IXIC', safe='')}",
        f"/api/intraday/{quote('^N225', safe='')}",
    ):
        r = cli.get(url)
        assert r.status_code == 200, (url, r.text)
        body = r.json()
        assert body["ok"] is True
        assert body["auction"] == []
        assert body["count"] == 60
        assert body["session"]["slot_count"] == len(body["session"]["slots"])
        assert body["session"]["start"] == body["session"]["slots"][0]
        assert body["session"]["end"] == body["session"]["slots"][-1]
        if "^IXIC" in url or "%5EIXIC" in url:
            assert body["session"]["start"] == "22:30"
            assert body["session"]["end"] == "04:59"
        else:
            assert body["session"]["start"] == "14:55"

    # 多日分时 t5（root + plugin）
    gq.intraday_calls.clear()
    for url in (
        f"/api/intraday_multi/{quote('^IXIC', safe='')}?days=5",
        f"/api/p/kline/intraday_multi/{quote('^IXIC', safe='')}?days=5",
    ):
        r = cli.get(url)
        assert r.status_code == 200, (url, r.text)
        body = r.json()
        assert body["ok"] is True
        assert "points" not in body
        assert len(body["days"]) == 5
        assert body["session"]["start"] == "22:30"
        assert all(d["count"] == 60 and d["prev_close"] is not None for d in body["days"])

    # 盘后也绝不用含 ^ 或 = 的缓存名落盘
    assert not any("^" in w or "=" in w for w in cache_writes), cache_writes


def test_global_auxiliary_endpoints_zero_400_500(tmp_path: Path) -> None:
    cli, _, _, _ = _make_client(tmp_path)
    for raw_code in ("^N225", "^KS11", "NQ=F", "^IXIC", "^GSPC", "^DJI"):
        enc = quote(raw_code, safe="")
        for path in (
            f"/api/p/kline/bars/{enc}?limit=30",
            f"/api/p/kline/quote/{enc}",
            f"/api/p/kline/bg/{enc}?limit=30",
            f"/api/kline_bg/{enc}?mode=l2",
            f"/api/kline_bg/{enc}?mode=stock",
            f"/api/quote5/{enc}",
            f"/api/p/kline/quote5/{enc}",
            f"/api/volume_profile/{enc}",
            f"/api/p/kline/volume_profile/{enc}",
            f"/api/volume_ticks/{enc}",
            f"/api/p/kline/volume_ticks/{enc}",
            f"/api/f10_brief/{enc}",
            f"/api/f10_brief/{enc}/quick",
            f"/api/p/kline/dna/{enc}",
        ):
            r = cli.get(path)
            assert r.status_code == 200, (path, r.status_code, r.text)

    q5 = cli.get(f"/api/p/kline/quote5/{quote('^N225', safe='')}").json()
    assert q5["ok"] is True
    assert q5["price"] == 39250.5 and q5["last"] == 39250.5
    assert q5["pre_close"] == 39000.0
    assert q5["open"] == 39080.0 and q5["high"] == 39310.0 and q5["low"] == 38990.0
    assert q5["change_pct"] == 0.642
    assert q5["bids"] == [] and q5["asks"] == [] and q5["ticks"] == []

    # sparks 混合外盘与 A 股 + OHLCV
    sp = cli.get("/api/p/kline/sparks?codes=^N225,NQ=F,600519.SH&tail=20&limit=120&ohlcv=1")
    assert sp.status_code == 200, sp.text
    sd = sp.json()
    for c in ("^N225", "NQ=F", "600519.SH"):
        assert c in sd["items"], (c, list(sd["items"]))
        it = sd["items"][c]
        assert len(it["c"]) == 20 and len(it["o"]) == 20 and len(it["h"]) == 20 and len(it["l"]) == 20
        assert len(it["y"]) == 20 and len(it["w"]) == 20
        assert it["w"][-1] is not None


def test_global_sim_replay_sealed_zero_leak(tmp_path: Path) -> None:
    cli, gq, _, _ = _make_client(tmp_path, replay=True)
    enc = quote("^IXIC", safe="")

    rk = cli.get(f"/api/kline/{enc}?period=d&limit=240")
    assert rk.status_code == 200
    kd = rk.json()
    assert kd["stale"] is True and kd["bars"] == [] and kd["sim_sealed"] is True
    assert "时光机回放态已封存外盘 K 线" in kd["notice"]

    ri = cli.get(f"/api/intraday/{enc}")
    assert ri.status_code == 200
    id_body = ri.json()
    assert id_body["stale"] is True and id_body["points"] == [] and id_body["reason"] == "sim_sealed"

    rip = cli.get(f"/api/p/kline/intraday/{enc}")
    assert rip.status_code == 200 and rip.json()["reason"] == "sim_sealed"

    rm = cli.get(f"/api/intraday_multi/{enc}?days=5")
    assert rm.status_code == 200
    assert rm.json()["stale"] is True and rm.json()["days"] == [] and rm.json()["reason"] == "sim_sealed"

    rq5 = cli.get(f"/api/p/kline/quote5/{enc}")
    assert rq5.status_code == 200 and rq5.json()["last"] is None and rq5.json()["sim_sealed"] is True

    rq = cli.get(f"/api/p/kline/quote/{enc}")
    assert rq.status_code == 200 and rq.json()["bar"] is None

    # 回放态零调用外盘实盘行情接口（防未来剧透）
    assert gq.kline_calls == []
    assert gq.intraday_calls == []
    assert gq.quote_calls == []


def test_overnight_minute_bars_monotonic_alignment() -> None:
    """跨午夜分钟 K 线对齐为严格递增的真实时间轴（兼容 LightweightCharts）。"""
    us_raw = [
        {"t": "20261210 23:30", "o": 20000, "h": 20050, "l": 19980, "c": 20020, "v": 100, "amount": 0},
        {"t": "20261210 00:30", "o": 20020, "h": 20060, "l": 20010, "c": 20040, "v": 100, "amount": 0},
        {"t": "20261210 05:00", "o": 20040, "h": 20080, "l": 20030, "c": 20070, "v": 100, "amount": 0},
        {"t": "20261211 23:30", "o": 20070, "h": 20100, "l": 20050, "c": 20090, "v": 100, "amount": 0},
        {"t": "20261211 00:30", "o": 20090, "h": 20120, "l": 20080, "c": 20110, "v": 100, "amount": 0},
    ]
    us_out = global_bars._merge_and_align_pages([global_bars._clean_bars(us_raw, intraday=True)], intraday=True)
    us_ts = [b["t"] for b in us_out]
    assert us_ts == ["20261210 23:30", "20261211 00:30", "20261211 05:00", "20261211 23:30", "20261212 00:30"]
    assert [b["c"] for b in us_out] == [20020.0, 20040.0, 20070.0, 20090.0, 20110.0]

    jp_raw = [
        {"t": "20261211 22:55", "o": 58000, "h": 58100, "l": 57900, "c": 58050, "v": 100, "amount": 0},
        {"t": "20261211 00:55", "o": 58050, "h": 58150, "l": 58000, "c": 58100, "v": 100, "amount": 0},
        {"t": "20261211 14:30", "o": 58100, "h": 58200, "l": 58050, "c": 58150, "v": 100, "amount": 0},
        {"t": "20261214 15:55", "o": 58150, "h": 58250, "l": 58100, "c": 58200, "v": 100, "amount": 0},
        {"t": "20261214 00:55", "o": 58200, "h": 58300, "l": 58150, "c": 58250, "v": 100, "amount": 0},
        {"t": "20261214 08:10", "o": 58250, "h": 58350, "l": 58200, "c": 58300, "v": 100, "amount": 0},
    ]
    jp_out = global_bars._merge_and_align_pages([global_bars._clean_bars(jp_raw, intraday=True)], intraday=True)
    jp_ts = [b["t"] for b in jp_out]
    assert jp_ts == [
        "20261210 22:55", "20261211 00:55", "20261211 14:30",
        "20261213 15:55", "20261214 00:55", "20261214 08:10",
    ]
    assert [b["c"] for b in jp_out] == [58050.0, 58100.0, 58150.0, 58200.0, 58250.0, 58300.0]


def test_fallback_specs_parity_with_core_quotes_ex() -> None:
    """兜底映射表与 core/quotes_ex.py::GLOBAL_INDEX_SPECS 逐项对齐。"""
    from app.core import quotes_ex

    assert set(global_bars._FALLBACK_SPECS) == set(quotes_ex.GLOBAL_INDEX_SPECS)
    for k, spec in quotes_ex.GLOBAL_INDEX_SPECS.items():
        assert global_bars._FALLBACK_SPECS[k]["ex_code"] == spec["ex_code"]
        assert global_bars._FALLBACK_SPECS[k]["market"] == spec["market"]


def test_v2_frontend_global_index_node_runtime() -> None:
    node = shutil.which("node") or (
        r"C:\Program Files\nodejs\node.exe" if Path(r"C:\Program Files\nodejs\node.exe").exists() else None
    )
    if not node:
        pytest.skip("未找到 node")

    script = """
import assert from 'node:assert/strict';
import { isGlobalIndex, isMarketIndex, isStockCode, isTiIndex, createKlineStore } from './app/plugins/kline/frontend/v2/store.js?v=0.9.72';
import { computeIntradayTimeTicks, normalizeIntradayPayload, paintIntradayCanvas } from './app/plugins/kline/frontend/v2/chart_intraday.js?v=0.9.72';
import { mountOrderDrawer } from './app/plugins/kline/frontend/v2/drawer_order.js?v=0.9.72';
import { mountQuoteDrawer } from './app/plugins/kline/frontend/v2/drawer_quote.js?v=0.9.72';
import { mountF10Drawer } from './app/plugins/kline/frontend/v2/drawer_f10.js?v=0.9.72';
import { mountScoreDrawer } from './app/plugins/kline/frontend/v2/drawer_score.js?v=0.9.72';

// 1. store.js classifiers
for (const c of ['^N225', '^KS11', 'NQ=F', '^IXIC', '^GSPC', '^DJI', 'A_NDX', 'NK0Y', 'HSI']) {
  assert.equal(isGlobalIndex(c), true, c + ' should be global');
  assert.equal(isMarketIndex(c), true, c + ' should be marketIndex');
  assert.equal(isStockCode(c), false, c + ' should not be stock');
  assert.equal(isTiIndex(c), false, c + ' should not be ti');
}
assert.equal(isGlobalIndex('600519.SH'), false);
assert.equal(isGlobalIndex('000001.SH'), false);
assert.equal(isGlobalIndex('885728.TI'), false);
assert.equal(isMarketIndex('000001.SH'), true);

const st = createKlineStore({ storage: null, remoteSync: false });
st.openStock({ code: '^N225', name: '日经225', period: 't' });
assert.equal(st.get().isGlobal, true);
assert.equal(st.get().isMarketIndex, true);
assert.equal(st.get().isTi, false);
assert.equal(st.get().period, 't');
assert.equal(st.setPeriod('m15'), true);
assert.equal(st.setPeriod('t5'), true);

// 2. chart_intraday.js X-axis ticks (A-share unchanged, global sampled 5 ticks)
const cnTicks = computeIntradayTimeTicks({ slotsPerDay: 241, times: ['09:30', '09:31'] });
assert.deepEqual(cnTicks, [[0, '09:30', 'left'], [60, '10:30', 'center'], [120, '11:30·13:00', 'center'], [180, '14:00', 'center'], [240, '15:00', 'right']]);

const usSlots = [];
for (let i = 0; i < 390; i += 1) {
  const m = (22 * 60 + 30 + i) % (24 * 60);
  usSlots.push(String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0'));
}
const usTicks = computeIntradayTimeTicks({ slotsPerDay: usSlots.length, times: usSlots });
assert.equal(usTicks.length, 5);
assert.equal(usTicks[0][1], '22:30');
assert.equal(usTicks[4][1], '04:59');
assert.equal(usTicks[0][2], 'left');
assert.equal(usTicks[4][2], 'right');

// paintIntradayCanvas smoke with mock 2D context on overnight session
const drawnTexts = [];
const mockCtx = {
  setTransform() {}, clearRect() {}, save() {}, restore() {},
  beginPath() {}, moveTo() {}, lineTo() {}, closePath() {},
  stroke() {}, fill() {}, fillRect() {}, setLineDash() {}, arc() {},
  createLinearGradient: () => ({ addColorStop() {} }),
  measureText: (t) => ({ width: String(t).length * 6 }),
  fillText(t) { drawnTexts.push(String(t)); },
};
const mockCanvas = { width: 640, height: 320, clientWidth: 640, clientHeight: 320, getContext: () => mockCtx };
const payload = {
  code: '^IXIC', date: '20261212', prev_close: 20000,
  session: { start: '22:30', end: '04:59', slots: usSlots, slot_count: usSlots.length },
  auction: [],
  points: usSlots.slice(0, 30).map((t, i) => ({ t, close: 20000 + i * 2, avg: 20000 + i, volume: 100, amount: 0 })),
};
const res = paintIntradayCanvas(mockCanvas, payload, { width: 640, height: 320, showAuction: false });
assert.ok(res && res.layout && res.series.ok);
assert.ok(drawnTexts.includes('22:30') && drawnTexts.includes('04:59'), JSON.stringify(drawnTexts));
assert.ok(!drawnTexts.includes('11:30·13:00'), 'must not draw A-share lunch tick on US session');

// 3. Minimal fake DOM for drawer_order / drawer_quote / drawer_f10 / drawer_score
function mkEl(tag = 'div') {
  const el = {
    tagName: tag.toUpperCase(), className: '', innerHTML: '', textContent: '', hidden: false,
    children: [], style: {}, dataset: {}, attrs: {},
    classList: { toggle() {}, add() {}, remove() {}, contains: () => false },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] ?? null; },
    appendChild(c) { this.children.push(c); return c; },
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener() {}, removeEventListener() {},
    contains: () => false,
  };
  return el;
}
const fakeDoc = {
  hidden: false,
  createElement: (t) => mkEl(t),
  addEventListener() {}, removeEventListener() {},
  defaultView: null,
};
globalThis.document = fakeDoc;

st.set({ rightDrawerOpen: true, rightDrawerTab: 'order' });
const ordEl = mkEl(); ordEl.ownerDocument = fakeDoc;
let quoteCalls = 0;
const fakeCache = {
  getQuote5: async () => { quoteCalls += 1; return { code: '^N225', ex_code: 'NK0Y', last: 39250.5, pre_close: 39000, open: 39080, high: 39310, low: 38990, change: 250.5, change_pct: 0.64, asks: [], bids: [], ticks: [], quote_time: '2026-12-12' }; },
  getF10: async () => ({ code: '^N225' }),
  getScore: async () => null,
  getDna: async () => null,
  abortScope() {},
};
const ord = mountOrderDrawer(ordEl, st, fakeCache, {});
assert.ok(ordEl.innerHTML.includes('外盘指数不支持纸盘下单'), ordEl.innerHTML);
assert.equal(quoteCalls, 0, 'order drawer must not call quote5 for global index');
ord.unmount();

st.set({ rightDrawerTab: 'quote' });
const qEl = mkEl(); qEl.ownerDocument = fakeDoc;
const qd = mountQuoteDrawer(qEl, st, fakeCache, {});
await qd.refresh(true);
assert.ok(qEl.innerHTML.includes('39250.50') && qEl.innerHTML.includes('外盘指数无五档盘口与逐笔'), qEl.innerHTML);
qd.unmount();

st.set({ rightDrawerTab: 'f10' });
const fEl = mkEl(); fEl.ownerDocument = fakeDoc;
const f10 = mountF10Drawer(fEl, st, fakeCache);
assert.ok(fEl.innerHTML.includes('暂无 F10 基本面'), fEl.innerHTML);
f10.unmount();

st.set({ rightDrawerTab: 'score' });
const scEl = mkEl(); scEl.ownerDocument = fakeDoc;
const sc = mountScoreDrawer(scEl, st, fakeCache);
assert.ok(scEl.children[0].children[0].textContent.includes('暂无 v6 体检'));
sc.unmount();

console.log('GLOBAL_FRONTEND_RUNTIME_OK');
""".strip()

    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")
    assert "GLOBAL_FRONTEND_RUNTIME_OK" in (proc.stdout or "")
