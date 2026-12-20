# -*- coding: utf-8 -*-
"""kline Stock-DNA 体检端点（`/api/p/kline/dna/{ts_code}`）单元测试。"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.plugins.kline import backend  # noqa: E402
from app.plugins.kline import dna as dna_mod  # noqa: E402


def _make_track_db(path: Path, ts_code: str, bars: List[tuple], scale: float = 1.0, offset: float = 0.0) -> None:
    """创建最小 track_pool.db（kline + factor + factor_health）。"""
    con = sqlite3.connect(str(path))
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS kline(
            ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL,
            close REAL, vol REAL, amount REAL, PRIMARY KEY(ts_code, trade_date)
        );
        CREATE TABLE IF NOT EXISTS factor(
            ts_code TEXT, trade_date TEXT, qfq_scale REAL, qfq_offset REAL,
            PRIMARY KEY(ts_code, trade_date)
        );
        CREATE TABLE IF NOT EXISTS factor_health(
            ts_code TEXT PRIMARY KEY, status TEXT
        );
        """
    )
    for d8, o, h, l, c, v, amt in bars:
        con.execute(
            "INSERT OR REPLACE INTO kline VALUES(?,?,?,?,?,?,?,?)",
            (ts_code, d8, o, h, l, c, v, amt),
        )
        con.execute(
            "INSERT OR REPLACE INTO factor VALUES(?,?,?,?)",
            (ts_code, d8, scale, offset),
        )
    con.commit()
    con.close()


def _synth_daily_bars(n: int = 40, start_date: str = "20260102") -> List[tuple]:
    """生成 n 根平稳日线，再由测试按需覆写大阳/A杀/假破事件。"""
    dt = datetime.strptime(start_date, "%Y%m%d")
    out: List[tuple] = []
    px = 10.0
    for i in range(n):
        while dt.weekday() >= 5:
            dt += timedelta(days=1)
        d8 = dt.strftime("%Y%m%d")
        out.append((d8, px, px * 1.01, px * 0.99, px, 10000.0, px * 10000.0))
        dt += timedelta(days=1)
    return out


class _BarObj:
    def __init__(self, dt: datetime, o: float, h: float, l: float, c: float, lots: float = 100.0):
        self.time = dt
        self.open = o
        self.high = h
        self.low = l
        self.close = c
        self.volume_lots = lots
        self.amount = c * lots * 100.0


class _FakeQuotes:
    def __init__(self, m5_items: Optional[List[Any]] = None, daily_items: Optional[List[Any]] = None, boom_5m: bool = False):
        self._m5_items = m5_items
        self._daily_items = daily_items or []
        self._boom_5m = boom_5m
        self.m5_calls = 0

    def normalize(self, code: str) -> Optional[str]:
        s = str(code or "").strip().upper()
        if "." in s:
            body, _, sfx = s.partition(".")
            if len(body) == 6 and body.isdigit() and sfx in ("SH", "SZ", "BJ"):
                return sfx.lower() + body
        return None

    def daily_bars(self, glb: str, count: int = 280, adjust: Optional[str] = "qfq") -> List[Any]:
        return self._daily_items[-count:] if count else list(self._daily_items)

    def call(self, method: str, glb: str, **kwargs: Any) -> Any:
        if method == "bars.get" and kwargs.get("period") == "5m":
            self.m5_calls += 1
            if self._boom_5m:
                raise RuntimeError("5m feed down")
            if self._m5_items is None:
                return None

            class _Res:
                def __init__(self, items: List[Any]):
                    self.bars = items

            return _Res(self._m5_items)
        return None


class _FakeCtx:
    def __init__(
        self,
        *,
        db_path: Optional[Path] = None,
        index_db_path: Optional[Path] = None,
        outputs: Optional[Dict[tuple, Any]] = None,
        quotes: Any = None,
    ):
        self._db_path = db_path
        self._index_db_path = index_db_path
        self._outputs = outputs or {}
        self.quotes = quotes
        self.output_reads: List[tuple] = []

    def db_read(self, name: str) -> sqlite3.Connection:
        if name == "track_pool.db" and self._db_path is not None:
            p = self._db_path
        elif name == "ths_index.db" and self._index_db_path is not None:
            p = self._index_db_path
        else:
            raise FileNotFoundError(name)
        con = sqlite3.connect(f"file:{str(p).replace(chr(92), '/')}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        return con

    def output_read(self, plugin_id: str, name: str, default: Any = None) -> Any:
        self.output_reads.append((plugin_id, name))
        return self._outputs.get((plugin_id, name), default)


def _client(ctx: Any) -> TestClient:
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/kline")
    return TestClient(app)


@pytest.fixture(autouse=True)
def _reset_cache():
    dna_mod.clear_dna_cache()
    yield
    dna_mod.clear_dna_cache()


def test_route_registered_and_declared_in_shadow_check() -> None:
    router = backend.register(_FakeCtx())
    assert "/dna/{ts_code}" in {r.path for r in router.routes}
    from tools import shadow_check
    assert "/api/p/kline/dna/{ts_code}" in shadow_check.DECLARED_NEW_ROUTES


@pytest.mark.parametrize(
    "bad_code",
    ["510300.SH", "159915.SZ", "000001.SH", "399001.SZ", "881101.TI", "ALL", "000300.CSI", "abcdef"],
)
def test_non_ashare_returns_unavailable_200(bad_code: str) -> None:
    c = _client(_FakeCtx())
    resp = c.get(f"/api/p/kline/dna/{bad_code}")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "ok": True,
        "available": False,
        "code": bad_code,
        "reason": "仅支持 A 股个股 DNA 体检",
    }


def test_score_cache_plus_local_daily_full_contract(tmp_path: Path) -> None:
    bars = _synth_daily_bars(40)
    # 制造 2 根大阳脉冲（第 20 根：次日后回落触发 akill；第 33 根：稳步上行非 akill）
    d20 = bars[20][0]
    bars[20] = (d20, 10.0, 10.9, 10.0, 10.8, 25000.0, 270000.0)  # +8%
    bars[21] = (bars[21][0], 10.7, 10.8, 10.2, 10.3, 18000.0, 185000.0)
    bars[22] = (bars[22][0], 10.2, 10.3, 9.8, 9.9, 15000.0, 148000.0)   # close <= o(10.0) -> akill=True
    bars[23] = (bars[23][0], 9.9, 10.0, 9.7, 9.8, 12000.0, 117000.0)
    bars[24] = (bars[24][0], 9.8, 9.9, 9.6, 9.7, 11000.0, 106000.0)
    bars[25] = (bars[25][0], 9.7, 9.8, 9.5, 9.6, 11000.0, 105000.0)

    d33 = bars[33][0]
    bars[33] = (d33, 10.1, 10.8, 10.0, 10.7, 22000.0, 235000.0)  # +7%
    for k in range(34, 40):
        bars[k] = (bars[k][0], 10.8, 11.2, 10.7, 11.0, 14000.0, 154000.0)

    db_path = tmp_path / "track_pool.db"
    _make_track_db(db_path, "600519.SH", bars, scale=0.5, offset=1.0)

    score_latest = {
        "meta": {"asof": "2026-03-05"},
        "rows": [
            {
                "code6": "600519",
                "dna_r3_tox": 0.9321,
                "dna_r3_score": 6.8,
                "dna_r1_pct": 0.95,
                "dna_r2_pct": 0.9142,
                "dna_badge": "独立恶庄高危",
                "sec_vol_pct": 0.84,
                "sec_vol_badge": "高波板块",
                "dna_idio_akill_120": 3,
                "dna_victim_akill_120": 1,
                "dna_idio_fbrk_250": 2,
                "dna_drift_alarm": True,
            }
        ],
    }
    events_latest = {
        "meta": {"asof": "2026-03-05", "ver": "r3_v1"},
        "mkt_ctx": {"dates": [], "mkt_ret5": []},
        "events": {
            "600519": [
                {"d": "20260210", "t": "akill", "r5": -8.4, "l2_r5": 1.2},
                {"d": "20260220", "t": "fbrk", "r5": -5.1, "l2_r5": 0.5},
            ]
        },
    }

    ctx = _FakeCtx(
        db_path=db_path,
        outputs={
            ("score", "latest"): score_latest,
            ("score", "dna_events_latest"): events_latest,
        },
    )
    c = _client(ctx)
    r1 = c.get("/api/p/kline/dna/600519.SH")
    assert r1.status_code == 200
    body = r1.json()

    assert body["ok"] is True
    assert body["available"] is True
    assert body["code"] == "600519.SH"
    assert body["code6"] == "600519"
    assert body["asof"] == "2026-03-05"
    assert body["source"] == "score_cache+local_daily"

    s = body["summary"]
    assert s["r3_tox"] == 0.9321
    assert s["r3_score"] == 6.8
    assert s["r1_pct"] == 0.95
    assert s["r2_pct"] == 0.9142
    assert s["badge"] == "吃人屠夫"
    assert s["level"] == "bad"
    assert s["sec_vol_pct"] == 0.84
    assert s["sec_vol_badge"] == "高波板块"
    assert s["idio_akill_120"] == 3
    assert s["victim_akill_120"] == 1
    assert s["idio_fbrk_250"] == 2
    assert s["drift_alarm"] is True
    assert isinstance(s["verdict"], str) and "独立恶庄高危" in s["verdict"]

    assert len(body["markers"]) == 2
    assert body["markers"][0]["d"] == "20260210"
    assert body["markers"][0]["t"] == "akill"
    assert body["markers"][0]["label"] == "独立A杀"
    assert body["markers"][0]["r5"] == -8.4
    assert body["markers"][0]["l2_r5"] == 1.2
    assert body["markers"][0]["excess_r5"] == -9.6
    assert body["markers"][1]["d"] == "20260220"
    assert body["markers"][1]["t"] == "fbrk"
    assert body["markers"][1]["label"] == "20日假突破"
    assert body["markers"][1]["r5"] == -5.1
    assert body["markers"][1]["l2_r5"] == 0.5
    assert body["markers"][1]["excess_r5"] == -5.6

    # box250 已应用 qfq factor (scale=0.5, offset=1.0)
    assert body["box250"] is not None
    assert body["box250"]["low"] == round(9.5 * 0.5 + 1.0, 3)
    assert body["box250"]["high"] == round(11.2 * 0.5 + 1.0, 3)
    assert body["box250"]["close"] == round(11.0 * 0.5 + 1.0, 3)
    assert 0.0 <= body["box250"]["pos_pct"] <= 100.0

    # impulses：最新在前
    assert len(body["impulses"]) == 2
    assert body["impulses"][0]["d"] == d33
    assert body["impulses"][0]["akill"] is False
    assert body["impulses"][1]["d"] == d20
    assert body["impulses"][1]["akill"] is True
    assert body["impulses"][1]["t1"] is not None
    assert body["impulses"][1]["t5"] is not None

    # 默认不请求 5m；m5 深检已退役（2026-12-19），固定返退役态
    assert body["m5"]["requested"] is False
    assert body["m5"]["available"] is False
    assert body["m5"]["status"] == "retired"

    # 二次请求命中 TTL 内存缓存，不重复读盘
    assert len(ctx.output_reads) == 2
    r2 = c.get("/api/p/kline/dna/600519.SH")
    assert r2.status_code == 200
    assert len(ctx.output_reads) == 2


def test_local_daily_fallback_when_missing_from_score_and_victim_exemption(tmp_path: Path) -> None:
    """未入 score/latest.json 的合法 A 股：仍计算 box250/impulses/近似 R1 markers，大盘暴跌日免责。"""
    bars = _synth_daily_bars(45, start_date="20260102")
    # 事件 1（独立 A 杀）：第 10 根 +8% 大阳，第 15 根跌回 9.5（r5=-12%），大盘平稳 (+1%)
    bars[10] = (bars[10][0], 10.0, 10.9, 10.0, 10.8, 25000.0, 270000.0)
    for k in range(11, 25):
        bars[k] = (bars[k][0], 9.6, 9.7, 9.4, 9.5, 18000.0, 171000.0)
    d_idio = bars[15][0]

    # 事件 2（大盘连累 A 杀）：第 25 根 +8% 大阳，第 30 根跌回 9.0，但大盘同期暴跌 -6% -> 应免责!
    bars[25] = (bars[25][0], 9.5, 10.4, 9.5, 10.3, 25000.0, 257500.0)
    for k in range(26, 45):
        bars[k] = (bars[k][0], 9.1, 9.2, 8.9, 9.0, 18000.0, 162000.0)
    d_victim = bars[30][0]

    db_path = tmp_path / "track_pool.db"
    _make_track_db(db_path, "300750.SZ", bars)

    events_latest = {
        "meta": {"asof": "2026-03-10", "ver": "r3_v1"},
        "mkt_ctx": {
            "dates": [d_idio, d_victim],
            "mkt_ret5": [0.01, -0.06],
        },
        "events": {},
    }
    ctx = _FakeCtx(
        db_path=db_path,
        outputs={("score", "dna_events_latest"): events_latest},
    )
    body = _client(ctx).get("/api/p/kline/dna/300750.SZ").json()

    assert body["ok"] is True
    assert body["available"] is True
    assert body["source"] == "local_daily_only"
    assert body["summary"]["level"] == "na"
    assert body["summary"]["r3_tox"] is None
    assert body["summary"]["idio_akill_120"] == 1
    assert body["summary"]["victim_akill_120"] == 1
    assert len(body["markers"]) == 1
    assert body["markers"][0]["d"] == d_idio
    assert body["markers"][0]["t"] == "akill"
    assert body["markers"][0]["label"] == "独立A杀"
    assert body["box250"] is not None
    assert len(body["impulses"]) == 2


def test_m5_retired_fixed_state_no_5m_fetch(tmp_path: Path) -> None:
    """2026-12-19：5分钟笑面虎深检已下线，include_5m=1 也不拉 5m K线，只返固定退役态。"""
    bars = _synth_daily_bars(25)
    db_path = tmp_path / "track_pool.db"
    _make_track_db(db_path, "000001.SZ", bars)
    score_latest = {
        "meta": {"asof": "2026-02-15"},
        "rows": [
            {
                "code6": "000001",
                "dna_r3_tox": 0.42,
                "dna_r3_score": 58.0,
                "dna_r1_pct": 0.40,
                "dna_r2_pct": 0.44,
                "dna_badge": "",
                "sec_vol_pct": 0.30,
                "sec_vol_badge": "",
                "dna_idio_akill_120": 0,
                "dna_victim_akill_120": 0,
                "dna_idio_fbrk_250": 0,
                "dna_drift_alarm": False,
            }
        ],
    }

    # 1) include_5m=1 固定返退役态
    ctx_no_q = _FakeCtx(db_path=db_path, outputs={("score", "latest"): score_latest}, quotes=None)
    b1 = _client(ctx_no_q).get("/api/p/kline/dna/000001.SZ?include_5m=1").json()
    assert b1["m5"] == {"requested": True, "available": False, "status": "retired", "n_bars": 0, "n_days": 0, "spike_fade_rate": None, "down_vol_share": None, "disguised_flag": False, "note": "5分钟笑面虎深检已按实证回测下线"}

    # 2) 即使给了 5m 行情源也不拉取（m5_calls 保持 0）
    fq = _FakeQuotes(m5_items=[_BarObj(datetime(2026, 2, 15, 9, 35), 10.0, 10.20, 9.85, 9.88, lots=500.0)], boom_5m=True)
    ctx_ok = _FakeCtx(db_path=db_path, outputs={("score", "latest"): score_latest}, quotes=fq)
    b2 = _client(ctx_ok).get("/api/p/kline/dna/000001.SZ?include_5m=1").json()
    assert fq.m5_calls == 0
    assert b2["m5"]["status"] == "retired" and b2["m5"]["available"] is False


def test_clean_verdict_does_not_contradict_positive_idio_akill() -> None:
    """level='clean' 但近半年有独立A杀时，verdict 不得声称未见独立A杀。"""
    v_pos = dna_mod._build_verdict(
        level="clean",
        r3_score=51.8,
        idio_akill_120=3,
        victim_akill_120=5,
        idio_fbrk_250=4,
        drift_alarm=False,
        sec_vol_badge="",
        has_bars=True,
    )
    assert "未见" not in v_pos
    assert "3 次独立A杀" in v_pos
    assert "健康分 52/100" in v_pos

    v_zero = dna_mod._build_verdict(
        level="clean",
        r3_score=95.9,
        idio_akill_120=0,
        victim_akill_120=0,
        idio_fbrk_250=0,
        drift_alarm=False,
        sec_vol_badge="",
        has_bars=True,
    )
    assert "未见独立A杀记录" in v_zero


def test_marker_forensic_curve_and_counter_sector_divergence(tmp_path: Path) -> None:
    """验证 marker 富化（起爆日/防守线/三线曲线）与近120日逆板块怪异度（且不冤枉抗跌日）。"""
    bars = _synth_daily_bars(50, start_date="20260102")
    # 制造事件：第 25 根为 20日假突破起爆日，第 30 根为 T+5 兑现日
    bars[25] = (bars[25][0], 10.0, 10.7, 9.95, 10.6, 22000.0, 233200.0)
    for k in range(26, 31):
        bars[k] = (bars[k][0], 10.2, 10.3, 9.6, 9.7, 15000.0, 145500.0)

    # 制造 2 天「板涨它砸」、1 天「逆势拔葱」、2 天「逆势抗跌」
    sec_rows: List[tuple] = []
    sec_px = 1000.0
    mkt_dates: List[str] = []
    mkt_ret1: List[float] = []
    mkt_ret5: List[float] = []
    for i, b in enumerate(bars):
        d8 = b[0]
        mr1 = 0.002
        sr1 = 0.002
        if i in (34, 35):
            # 板块大涨 +2%，个股大跌 -2% -> weird_dump
            sr1 = 0.02
            prev_c = bars[i - 1][4]
            c_new = round(prev_c * 0.98, 3)
            bars[i] = (d8, prev_c, prev_c * 1.005, c_new, c_new, 12000.0, 120000.0)
        elif i == 38:
            # 板块与大盘弱势，个股盘中拔葱 +4% 后回落 -> weird_spike
            sr1 = -0.012
            mr1 = -0.008
            prev_c = bars[i - 1][4]
            bars[i] = (d8, prev_c, round(prev_c * 1.045, 3), round(prev_c * 0.995, 3), round(prev_c * 1.002, 3), 18000.0, 180000.0)
        elif i in (41, 42):
            # 板块大跌 -2%，个股逆势稳涨 +1.5% 无长上影 -> strong_resist（绝不计入 weird）
            sr1 = -0.02
            mr1 = -0.01
            prev_c = bars[i - 1][4]
            c_new = round(prev_c * 1.015, 3)
            bars[i] = (d8, prev_c, round(c_new * 1.003, 3), prev_c * 0.998, c_new, 16000.0, 160000.0)
        sec_px = round(sec_px * (1.0 + sr1), 4)
        sec_rows.append(("881152.TI", d8, sec_px))
        mkt_dates.append(d8)
        mkt_ret1.append(mr1)
        mkt_ret5.append(0.01)

    track_db = tmp_path / "track_pool.db"
    _make_track_db(track_db, "600400.SH", bars)
    idx_db = tmp_path / "ths_index.db"
    con = sqlite3.connect(str(idx_db))
    con.execute("CREATE TABLE index_daily(code TEXT, date TEXT, c REAL)")
    con.executemany("INSERT INTO index_daily VALUES(?,?,?)", sec_rows)
    con.commit()
    con.close()

    score_latest = {
        "meta": {"asof": bars[-1][0]},
        "rows": [{
            "code6": "600400",
            "sector_code": "881152.TI",
            "sector_name": "物流",
            "dna_r3_tox": 0.45,
            "dna_r3_score": 55.0,
            "dna_r1_pct": 0.40,
            "dna_r2_pct": 0.50,
            "dna_badge": "",
            "sec_vol_pct": 0.25,
            "sec_vol_badge": "",
            "dna_idio_akill_120": 0,
            "dna_victim_akill_120": 1,
            "dna_idio_fbrk_250": 1,
            "dna_drift_alarm": False,
        }],
    }
    events_latest = {
        "meta": {"asof": bars[-1][0], "ver": "r3_v1"},
        "mkt_ctx": {"dates": mkt_dates, "mkt_ret1": mkt_ret1, "mkt_ret5": mkt_ret5},
        "events": {
            "600400": [{"d": bars[30][0], "t": "fbrk", "r5": -8.5, "l2_r5": 1.0}],
        },
    }
    ctx = _FakeCtx(
        db_path=track_db,
        index_db_path=idx_db,
        outputs={("score", "latest"): score_latest, ("score", "dna_events_latest"): events_latest},
    )
    body = _client(ctx).get("/api/p/kline/dna/600400.SH").json()
    assert body["summary"]["sector_name"] == "物流"
    m0 = body["markers"][0]
    assert m0["label"] == "20日假突破"
    assert m0["s_d"] == bars[25][0]
    assert m0["ref_label"] == "20日前高"
    assert m0["ref_price"] > 0
    assert m0["mkt_r5"] == 1.0
    assert m0["excess_r5"] == -9.5
    curve = m0["curve"]
    assert curve["t0_i"] == 2 and curve["t5_i"] == 7
    assert len(curve["stock"]) == len(curve["dates"]) == len(curve["sector"]) == len(curve["market"])

    dv = body["divergence"]
    assert dv["available"] is True
    assert dv["sector_name"] == "物流"
    assert dv["weird_dump_120"] >= 2
    assert dv["weird_spike_120"] >= 1
    assert dv["strong_resist_120"] >= 2
    assert dv["weird_days_120"] == dv["weird_dump_120"] + dv["weird_spike_120"]
    assert 0.0 <= dv["decouple_pct"] <= 100.0


def test_build_verdict_fb_zero_omits_fake_breakout_wording() -> None:
    """r3_v2：fb==0 时不再提「20日假突破」；fb>0 兼容旧快照/旧单测保持原话术。"""
    for lvl in ("warn", "mid"):
        v0 = dna_mod._build_verdict(lvl, 62.0, 2, 0, 0, False, "", True)
        assert "20日假突破" not in v0 and "独立A杀 2 次" in v0
        v4 = dna_mod._build_verdict(lvl, 62.0, 2, 0, 4, False, "", True)
        assert "4 次20日假突破" in v4
    v_clean = dna_mod._build_verdict("clean", 80.0, 2, 1, 0, False, "", True)
    assert "20日假突破" not in v_clean and "2 次独立A杀" in v_clean
    v_fb = dna_mod._build_verdict("clean", 80.0, 2, 1, 3, False, "", True)
    assert "3 次20日假突破" in v_fb
    v_fb_local = dna_mod._build_verdict("na", None, 0, 0, 0, False, "", True)
    assert "20日假突破" not in v_fb_local and "独立A杀 0 次" in v_fb_local


def test_local_r1_fallback_emits_no_fbrk_markers() -> None:
    """本地兜底扫描停止生成 fbrk markers，fb250 恒 0（r3_v2）。"""
    bars = _synth_daily_bars(50, start_date="20260102")
    d = bars[40][0]
    bars[40] = (d, 10.0, 10.75, 9.95, 10.7, 22000.0, 233200.0)  # 旧口径 20 日假突破起爆日
    for k in range(41, 46):
        bars[k] = (bars[k][0], 10.4, 10.5, 9.55, 9.6, 15000.0, 145500.0)  # T+5 兑现大跌
    bdict = [{"t": b[0], "o": b[1], "h": b[2], "l": b[3], "c": b[4], "v": b[5]} for b in bars]
    markers, ak120, vic120, fb250, drift = dna_mod._compute_local_r1_fallback(bdict, {})
    assert fb250 == 0
    assert all(m.get("t") == "akill" for m in markers)


def test_dna_module_passes_arch_guard_and_no_banned_substrings() -> None:
    from app.core.contract import scan_plugin_source

    dna_path = Path(__file__).resolve().parents[1] / "dna.py"
    src = dna_path.read_text(encoding="utf-8")
    hits = scan_plugin_source(src, "app/plugins/kline/dna.py", "kline", {"score"}, {"kline", "score"})
    assert hits == set(), f"dna.py 触发架构守门违规: {hits}"
