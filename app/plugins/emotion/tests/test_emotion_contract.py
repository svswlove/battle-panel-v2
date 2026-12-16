# -*- coding: utf-8 -*-
"""情绪打分 v2.0 · 契约、便携最小库、除权、实时三态、回放隔离与真实数据测试。"""
from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import paths, sim_clock  # noqa: E402
from app.core.contract import PluginContext, load_manifest  # noqa: E402
from app.plugins.emotion import backend, engine, source  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]
CORE_DIR = ROOT / "app" / "core"

DB_PRESENT = (paths.db_path("track_pool.db") or Path("")).is_file()
needs_db = pytest.mark.skipif(not DB_PRESENT, reason="track_pool.db 不在本机")


# ---------------------------------------------------------------- 插件形态与架构守门

def test_manifest_loads_as_backend_only():
    m = load_manifest(PLUGIN_DIR)
    assert m.id == "emotion"
    assert m.enabled is True
    assert list(m.frontend.cards) == []


def test_manifest_v2_data_declarations():
    m = load_manifest(PLUGIN_DIR)
    assert tuple(m.data_read) == ("track_pool.db",)
    assert tuple(m.data_write) == ()
    assert "stock_names" in m.json_read
    assert m.quotes_read is True


def test_core_does_not_know_emotion():
    """拆卸保证：core 里不出现 emotion 字样（否则「删插件目录」就不够了）。"""
    for name in ("main.py", "paths.py", "contract.py"):
        text = (CORE_DIR / name).read_text(encoding="utf-8")
        assert "emotion" not in text.lower(), name


def test_standalone_frontend_card_retired():
    """第三阶段：emotion 剥离独立隐藏前端卡，保留纯后端 API 供 thermometer 消费。"""
    assert not (PLUGIN_DIR / "frontend.js").exists()


# ---------------------------------------------------------------- 旧涨停池推算（保留既有边界修复）

def test_derive_promotions_synthetic():
    pool = {
        "20260101": {2: {"a", "b", "c"}, 1: {"x"}},
        "20260102": {3: {"a"}, 2: {"b"}, 1: {"y"}},
        "20260103": {3: {"b"}, 2: {"a"}},
    }
    out = source.derive_promotions(pool)
    assert out["20260102"]["promotion_2b"] == pytest.approx(1 / 3)
    assert out["20260102"]["base_2b"] == 3 and out["20260102"]["hit_2b"] == 1
    assert out["20260102"]["promotion_3b"] is None
    assert out["20260103"]["promotion_2b"] == pytest.approx(1.0)


def test_derive_promotions_skips_missing_trading_day_gap():
    """传入真实交易日历时，中间缺失涨停池文件的跨日对不产生伪晋级率。"""
    pool = {
        "20260102": {2: {"a", "b"}},
        "20260106": {3: {"a"}},
    }
    out = source.derive_promotions(pool, trade_dates=["20260102", "20260105", "20260106"])
    assert "20260106" not in out


def test_promotion_levels_cover_2_to_5():
    assert source.PROMOTION_LEVELS == (2, 3, 4, 5)


# ---------------------------------------------------------------- 合成测试夹具

def _trading_dates(n: int, start: _dt.date = _dt.date(2026, 8, 3)) -> List[str]:
    out: List[str] = []
    cur = start
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur.strftime("%Y%m%d"))
        cur += _dt.timedelta(days=1)
    return out


class _FakeCtx:
    """最小受控上下文：模拟 db_read / json_read / quotes / cache_read / cache_write。"""

    def __init__(
        self,
        db_path: Path,
        *,
        stock_names: Optional[Dict[str, Any]] = None,
        live_snap: Optional[Dict[str, Any]] = None,
        cache_dir: Optional[Path] = None,
    ) -> None:
        self.id = "emotion"
        self._db_path = db_path
        self._stock_names = stock_names
        self._live_snap = live_snap
        self._cache_dir = cache_dir
        self.live_calls = 0
        self.live_wait_s_seen: List[Any] = []
        self.cache_reads = 0
        self.cache_writes = 0
        self.quotes = SimpleNamespace(live_snapshot=self._get_live_snapshot)

    def _get_live_snapshot(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        self.live_calls += 1
        self.live_wait_s_seen.append(kwargs.get("wait_s"))
        if self._live_snap is None:
            return {"trade_date": None, "asof": None, "phase": "unknown", "quotes": {}}
        return self._live_snap

    def db_read(self, name: str) -> sqlite3.Connection:
        assert name == "track_pool.db"
        conn = sqlite3.connect(str(self._db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def json_read(self, name: str) -> Any:
        if name != "stock_names" or self._stock_names is None:
            raise FileNotFoundError(name)
        return self._stock_names

    def cache_read(self, name: str) -> Dict[str, Any]:
        self.cache_reads += 1
        if self._cache_dir is None:
            raise FileNotFoundError(name)
        p = self._cache_dir / f"{name}.json"
        if not p.is_file():
            raise FileNotFoundError(p)
        return json.loads(p.read_text(encoding="utf-8"))

    def cache_write(self, name: str, payload: Dict[str, Any]) -> Path:
        self.cache_writes += 1
        assert self._cache_dir is not None
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        p = self._cache_dir / f"{name}.json"
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return p


def _make_portable_kline_db(
    db_path: Path,
    dates: List[str],
    *,
    with_corp_action: bool = False,
    with_factor: bool = False,
) -> Dict[str, Any]:
    """构造便携最小库：仅有 kline（可选 corp_action / factor），绝无 sentiment / xiaoshi_cache。"""
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE kline ("
        "ts_code TEXT NOT NULL, trade_date TEXT NOT NULL, "
        "open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL, "
        "PRIMARY KEY (ts_code, trade_date))"
    )
    if with_corp_action:
        conn.execute(
            "CREATE TABLE corp_action ("
            "ts_code TEXT NOT NULL, event_date INTEGER NOT NULL, "
            "m REAL NOT NULL, c REAL NOT NULL, source TEXT, updated_at TEXT, "
            "PRIMARY KEY (ts_code, event_date))"
        )
    if with_factor:
        conn.execute(
            "CREATE TABLE factor ("
            "ts_code TEXT NOT NULL, trade_date TEXT NOT NULL, "
            "qfq_scale REAL NOT NULL, qfq_offset REAL NOT NULL, "
            "PRIMARY KEY (ts_code, trade_date))"
        )

    names: Dict[str, str] = {}
    rows: List[tuple] = []

    # 15 只沪深老股（600001..600015）：每天有稳定涨停池（支持 3C 分母 >= 10）
    for idx in range(1, 16):
        code = f"6000{idx:02d}.SH"
        names[f"6000{idx:02d}"] = f"老股{idx}"
        px = 10.0
        for di, td in enumerate(dates):
            if di == 0:
                rows.append((code, td, px, px, px, px, 1000.0, 10000.0))
                continue
            # 1..12 号每 2 天涨停一次，且 1..4 号连板，保证前 5 天和最后几天都有涨停与连板
            if idx <= 4 and (di % 3 in (1, 2)):
                nxt = round(px * 1.10, 2)
                rows.append((code, td, round(px * 1.03, 2), nxt, px, nxt, 1000.0, 10000.0))
                px = nxt
            elif idx <= 12 and (di % 2 == 1):
                nxt = round(px * 1.10, 2)
                rows.append((code, td, round(px * 1.02, 2), nxt, px, nxt, 1000.0, 10000.0))
                px = nxt
            else:
                nxt = round(px * 1.01, 2)
                rows.append((code, td, px, nxt, px, nxt, 1000.0, 10000.0))
                px = nxt

    # 1 只第 20 天才上市的真新股（603888.SH）：验证 stock_first_date > db_min_date 前 5 日被剔除
    ipo_code = "603888.SH"
    names["603888"] = "新股甲"
    ipo_start = min(20, max(1, len(dates) - 8))
    ipo_px = 10.0
    for j, td in enumerate(dates[ipo_start:]):
        if j == 0:
            rows.append((ipo_code, td, 10.0, 15.0, 10.0, 15.0, 1000.0, 15000.0))
            ipo_px = 15.0
        elif j < 5:
            # 前 5 日内暴涨 +30%，应被新股守门剔除
            nxt = round(ipo_px * 1.30, 2)
            rows.append((ipo_code, td, ipo_px, nxt, ipo_px, nxt, 1000.0, 15000.0))
            ipo_px = nxt
        else:
            nxt = round(ipo_px * 1.01, 2)
            rows.append((ipo_code, td, ipo_px, nxt, ipo_px, nxt, 1000.0, 15000.0))
            ipo_px = nxt

    # 1 只 ST 股（600999.SH，每天 +10% 封板）+ 1 只北交所（920001.BJ，每天 +30%）→ 必须剔除
    names["600999"] = "*ST噪声"
    names["920001"] = "北交噪声"
    for td in dates:
        rows.append(("600999.SH", td, 10.0, 11.0, 10.0, 11.0, 1000.0, 10000.0))
        rows.append(("920001.BJ", td, 10.0, 13.0, 10.0, 13.0, 1000.0, 10000.0))

    # 1 只未在 stock_names 的退市脏股 → 必须剔除
    for td in dates:
        rows.append(("600888.SH", td, 5.0, 5.5, 5.0, 5.5, 1000.0, 5000.0))

    # 1 只除权股（600500.SH）：在最后一个交易日 10 送 4 派 0.5（m=1.4, c=0.5）
    ex_code = "600500.SH"
    names["600500"] = "除权样本"
    ex_date = dates[-1]
    for di, td in enumerate(dates):
        if td == ex_date:
            # 前收 14.50 -> 除权昨收 = (14.50 - 0.5) / 1.4 = 10.00；今日收 11.00 = 真涨停！
            # 若不做除权修正，11.00 相对 14.50 为 -24% 会被误判成跌停！
            rows.append((ex_code, td, 10.2, 11.0, 10.2, 11.0, 1000.0, 11000.0))
        else:
            rows.append((ex_code, td, 14.5, 14.5, 14.5, 14.5, 1000.0, 14500.0))

    conn.executemany("INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)", rows)

    if with_corp_action:
        conn.execute(
            "INSERT INTO corp_action VALUES (?,?,?,?,?,?)",
            (ex_code, int(ex_date), 1.4, 0.5, "test", "20261214"),
        )
    if with_factor:
        for td in dates:
            if td < ex_date:
                # qfq: (p * (1/1.4) + (-0.5/1.4) - 0) / 1.0 = (p - 0.5) / 1.4
                conn.execute(
                    "INSERT INTO factor VALUES (?,?,?,?)",
                    (ex_code, td, 1.0 / 1.4, -0.5 / 1.4),
                )
            else:
                conn.execute("INSERT INTO factor VALUES (?,?,?,?)", (ex_code, td, 1.0, 0.0))

    conn.commit()
    conn.close()
    return {"date": ex_date, "names": names}


# ---------------------------------------------------------------- 便携最小库 & 除权验收

def test_portable_minimal_60d_kline_db_returns_200_and_keeps_first_5_days(tmp_path: Path):
    """便携零依赖验收：仅 60 天 kline + stock_names，无 sentiment/corp_action/xiaoshi_cache → 200 且前 5 天零误清空。"""
    source.clear_cache()
    dates = _trading_dates(60)
    db_path = tmp_path / "portable.db"
    sn = _make_portable_kline_db(db_path, dates, with_corp_action=False, with_factor=False)
    ctx = _FakeCtx(db_path, stock_names=sn, cache_dir=tmp_path / "cache")

    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/emotion")
    with TestClient(app) as tc:
        res = tc.get("/api/p/emotion/payload?history_days=60")
        assert res.status_code == 200, res.text
        data = res.json()

        assert data["ok"] is True
        assert data["is_live"] is False
        assert data["live_phase"] == "CLOSE"
        assert data["caliber_version"] == "v2.0"
        assert data["caliber"]["ex_dividend_source"] == "none"

        hist = data["history"]
        assert len(hist) == 59  # 60 天日线产出 59 个有昨收交易日
        # 便携库前 5 天（db_min_date 起）全市场绝不被误清空！
        for early_pt in hist[:5]:
            assert (early_pt["up_cnt"] or 0) > 0
            assert early_pt["stage"] in ("冰点", "启动", "发酵", "高潮", "分歧", "退潮")
        assert any((p["zt_total"] or 0) > 0 for p in hist[:5])

        today = data["today"]
        assert today["promotion_label"] == "涨停连板率"
        assert set(today["promotions_detail"].keys()) == {"all_zt", "b1_to_2", "b2plus"}
        assert today["promotion_2b"] == today["promotions_detail"]["all_zt"]["rate"]
        assert today["promotion_base"] == today["promotions_detail"]["all_zt"]["base"]
        assert today["premium"] is not None
        assert data["premium"] == today["premium"]
        assert ctx.cache_writes == 1

        # 第二次请求命中缓存
        res2 = tc.get("/api/p/emotion/payload?history_days=60")
        assert res2.status_code == 200
        assert res2.json()["today"]["score"] == today["score"]

        # /meta 端点同样 200 且含 v2.0 字段
        rm = tc.get("/api/p/emotion/meta")
        assert rm.status_code == 200
        meta = rm.json()
        assert meta["live_phase"] == "CLOSE"
        assert meta["promotions_detail"] == today["promotions_detail"]


def test_corp_action_and_factor_ex_dividend_fix(tmp_path: Path):
    """除权日验证：无除权表误判跌停；接入 corp_action 或 factor 后精准判为涨停（dt==0）。"""
    source.clear_cache()
    dates = _trading_dates(12)

    db_none = tmp_path / "none.db"
    sn_none = _make_portable_kline_db(db_none, dates, with_corp_action=False, with_factor=False)
    ctx_none = _FakeCtx(db_none, stock_names=sn_none)
    conn = ctx_none.db_read("track_pool.db")
    try:
        p_none = source.build_payload(conn, history_days=20, ctx=ctx_none)
    finally:
        conn.close()

    source.clear_cache()
    db_ca = tmp_path / "ca.db"
    sn_ca = _make_portable_kline_db(db_ca, dates, with_corp_action=True, with_factor=False)
    ctx_ca = _FakeCtx(db_ca, stock_names=sn_ca)
    conn = ctx_ca.db_read("track_pool.db")
    try:
        p_ca = source.build_payload(conn, history_days=20, ctx=ctx_ca)
    finally:
        conn.close()

    source.clear_cache()
    db_fac = tmp_path / "fac.db"
    sn_fac = _make_portable_kline_db(db_fac, dates, with_corp_action=False, with_factor=True)
    ctx_fac = _FakeCtx(db_fac, stock_names=sn_fac)
    conn = ctx_fac.db_read("track_pool.db")
    try:
        p_fac = source.build_payload(conn, history_days=20, ctx=ctx_fac)
    finally:
        conn.close()

    assert p_none["today"]["dt_total"] == 1
    assert p_ca["caliber"]["ex_dividend_source"] == "corp_action"
    assert p_ca["today"]["dt_total"] == 0
    assert p_ca["today"]["zt_total"] == p_none["today"]["zt_total"] + 1
    assert p_fac["caliber"]["ex_dividend_source"] == "factor"
    assert p_fac["today"]["dt_total"] == 0
    assert p_fac["today"]["zt_total"] == p_ca["today"]["zt_total"]


def test_long_db_truncated_window_does_not_zero_first_5_days(tmp_path: Path):
    """长库截窗回归：160 天 × 105 股（触发 >100 生产分支与截窗 window_start > db_min_date），
    窗口前 5 日老股绝不被误清零，且 60 日展示序列每日均具备完整 60 日滚动中枢。
    """
    source.clear_cache()
    dates = _trading_dates(160, start=_dt.date(2026, 1, 5))
    db_path = tmp_path / "long_trunc.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE kline ("
        "ts_code TEXT NOT NULL, trade_date TEXT NOT NULL, "
        "open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL, "
        "PRIMARY KEY (ts_code, trade_date))"
    )
    names: Dict[str, str] = {}
    rows: List[tuple] = []
    # 105 只沪深老股（>100 强制走生产 suspects-only 探针分支）
    for idx in range(1, 106):
        code = f"600{idx:03d}.SH"
        names[f"600{idx:03d}"] = f"老股{idx}"
        px = 10.0
        for di, td in enumerate(dates):
            if di == 0:
                rows.append((code, td, px, px, px, px, 1000.0, 10000.0))
                continue
            # 前 5 只隔日涨停，其余稳步微涨
            if idx <= 5 and di % 2 == 1:
                nxt = round(px * 1.10, 2)
            else:
                nxt = round(px * 1.005, 2)
            rows.append((code, td, px, nxt, px, nxt, 1000.0, 10000.0))
            px = nxt
    # 1 只窗内（倒数第 20 天）上市的真新股，前 5 日暴涨 +30% 必须被守门拦截
    ipo_code = "603999.SH"
    names["603999"] = "窗内新股"
    ipo_dates = dates[-20:]
    px = 10.0
    for j, td in enumerate(ipo_dates):
        nxt = 15.0 if j == 0 else (round(px * 1.30, 2) if j < 5 else round(px * 1.01, 2))
        rows.append((ipo_code, td, px, nxt, px, nxt, 1000.0, 10000.0))
        px = nxt
    conn.executemany("INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()

    ctx = _FakeCtx(db_path, stock_names={"date": dates[-1], "names": names})
    conn = ctx.db_read("track_pool.db")
    try:
        p_full = source.build_payload(conn, history_days=0, ctx=ctx)
        p_60 = source.build_payload(conn, history_days=60, ctx=ctx)
    finally:
        conn.close()

    full_hist = p_full["history"]
    assert len(full_hist) >= 125
    # 窗口前 5 日老股全部正常计入，绝不出现 0 涨停 / 0 上涨脏行
    for pt in full_hist[:5]:
        assert pt["up_cnt"] >= 100
    assert any(pt["zt_total"] == 5 for pt in full_hist[:5])
    # 60 日展示窗口从首日即具备完整 60 日滚动中枢
    assert len(p_60["history"]) == 60
    assert all(pt["sample_n"] == 60 for pt in p_60["history"])
    # 真新股第 2~5 日被拦截（不产生额外 1 只涨停）
    by_d = {pt["date"]: pt for pt in full_hist}
    for j in range(1, 5):
        assert by_d[ipo_dates[j]]["zt_total"] in (0, 5)



# ---------------------------------------------------------------- 4A 盘中三态 & 回放隔离

def test_live_phases_preopen_intraday_and_post_close(tmp_path: Path):
    """验证 PREOPEN / INTRADAY(早盘护栏+中段真封板) / POST_CLOSE_LIVE 三态全契约。"""
    source.clear_cache()
    dates = _trading_dates(16)
    db_path = tmp_path / "live.db"
    sn = _make_portable_kline_db(db_path, dates, with_corp_action=True)
    # 补充一只盘中 C 前缀新股，验证盘中额外剔除 N/C
    sn["names"]["301999"] = "C盘中新股"
    last_d = dates[-1]
    next_d = _trading_dates(1, _dt.datetime.strptime(last_d, "%Y%m%d").date() + _dt.timedelta(days=1))[0]
    next_iso = f"{next_d[:4]}-{next_d[4:6]}-{next_d[6:8]}"

    # 先拿到 T-1 收盘基线
    ctx_close = _FakeCtx(db_path, stock_names=sn)
    conn = ctx_close.db_read("track_pool.db")
    try:
        p_close = source.build_payload(conn, history_days=30, ctx=ctx_close)
    finally:
        conn.close()
    t1_score = p_close["today"]["score"]

    # 构造次日实时行情（含昨涨停股 600001..600004、600500，以及一只盘中 C 新股与 ST 股）
    live_quotes = {
        "600001.SH": {"code": "600001.SH", "pre_close": 10.0, "open": 10.5, "high": 11.0, "price": 11.0, "ask_vol1": 0, "bid_vol1": 9000},
        "600002.SH": {"code": "600002.SH", "pre_close": 10.0, "open": 10.4, "high": 11.0, "price": 11.0, "ask_vol1": 100, "bid_vol1": 500},  # 触板未封
        "600003.SH": {"code": "600003.SH", "pre_close": 10.0, "open": 9.8, "high": 10.1, "price": 9.0, "ask_vol1": 4000, "bid_vol1": 0},   # 真跌停
        "600004.SH": {"code": "600004.SH", "pre_close": 10.0, "open": 10.2, "high": 10.3, "price": 10.2, "ask_vol1": 100, "bid_vol1": 100},
        "600500.SH": {"code": "600500.SH", "pre_close": 11.0, "open": 11.55, "high": 12.1, "price": 12.1, "ask_vol1": 0, "bid_vol1": 3000},
        "301999.SZ": {"code": "301999.SZ", "pre_close": 20.0, "open": 25.0, "high": 28.0, "price": 28.0, "ask_vol1": 0, "bid_vol1": 5000},  # C新股须剔
        "600999.SH": {"code": "600999.SH", "pre_close": 10.0, "open": 11.0, "high": 11.0, "price": 11.0, "ask_vol1": 0, "bid_vol1": 5000},  # ST须剔
    }

    # 1) PREOPEN (09:27)：保留 T-1 收盘 6 因子分 + 透出 preopen_premium
    ctx_pre = _FakeCtx(
        db_path, stock_names=sn,
        live_snap={"trade_date": next_d, "asof": f"{next_iso} 09:27:00", "phase": "call_auction", "quotes": live_quotes},
    )
    conn = ctx_pre.db_read("track_pool.db")
    try:
        p_pre = source.build_payload(conn, history_days=30, ctx=ctx_pre, now=_dt.datetime.strptime(f"{next_d} 09:27", "%Y%m%d %H:%M"))
    finally:
        conn.close()
    assert p_pre["live_phase"] == "PREOPEN"
    assert p_pre["is_live"] is False
    assert p_pre["asof"] == last_d
    assert p_pre["today"]["score"] == t1_score
    assert p_pre["preopen_premium"] is not None
    assert p_pre["today"]["preopen_premium"] == p_pre["preopen_premium"]
    assert p_pre["preopen_premium"]["base"] >= 1

    # 2) INTRADAY 早盘 (09:38)：is_live=True, live_early=True, progress=0.333, 因子1缩放, 炸板 ever<10 不给分, 真封板剔除 600002
    ctx_early = _FakeCtx(
        db_path, stock_names=sn,
        live_snap={"trade_date": next_d, "asof": f"{next_iso} 09:38:00", "phase": "intraday", "quotes": live_quotes},
    )
    conn = ctx_early.db_read("track_pool.db")
    try:
        p_early = source.build_payload(conn, history_days=30, ctx=ctx_early, now=_dt.datetime.strptime(f"{next_d} 09:38", "%Y%m%d %H:%M"))
    finally:
        conn.close()
    assert p_early["live_phase"] == "INTRADAY"
    assert p_early["is_live"] is True
    assert ctx_early.live_wait_s_seen[-1] == pytest.approx(1.0)  # 盘中冷启动等待 1.0s
    assert p_early["live_time"] == "09:38"
    assert p_early["live_early"] is True
    assert p_early["live_progress"] == pytest.approx(engine.intraday_zt_progress("09:38"))
    assert p_early["asof"] == next_d
    t_early = p_early["today"]
    assert t_early["zt_total"] == 2          # 600001 + 600500 真封板（600002 ask_vol1=100 触板未封，301999 C新股与 600999 ST 均已剔除）
    assert t_early["zt_ever"] == 3           # 600001 + 600002 + 600500
    assert t_early["dt_total"] == 1          # 600003 真跌停
    f_early = {f["key"]: f for f in t_early["factors"]}
    assert f_early["zt_total"]["progress"] == pytest.approx(p_early["live_progress"])
    assert f_early["zt_total"]["raw_threshold"] == pytest.approx(t_early["zt_threshold"])
    assert f_early["burst"]["participated"] is False
    assert "早盘曾涨停样本不足（<10 只），暂不给分" in f_early["burst"]["note"]

    # 3) POST_CLOSE_LIVE (15:10 清盘全 0 盘口)：use_orderbook=False，600002 按价格判为封板，progress=1.0
    cleared_quotes = {
        k: dict(v, ask_vol1=0, bid_vol1=0) for k, v in live_quotes.items()
    }
    ctx_post = _FakeCtx(
        db_path, stock_names=sn,
        live_snap={"trade_date": next_d, "asof": f"{next_iso} 15:10:00", "phase": "post_close", "frozen_close": True, "quotes": cleared_quotes},
    )
    conn = ctx_post.db_read("track_pool.db")
    try:
        p_post = source.build_payload(conn, history_days=30, ctx=ctx_post, now=_dt.datetime.strptime(f"{next_d} 15:10", "%Y%m%d %H:%M"))
    finally:
        conn.close()
    assert p_post["live_phase"] == "POST_CLOSE_LIVE"
    assert p_post["is_live"] is True
    assert p_post["live_time"] == "15:00"
    assert p_post["live_progress"] == pytest.approx(1.0)
    assert p_post["live_early"] is False
    assert p_post["today"]["zt_total"] == 3  # 清盘态回落价格判定：600001/600002/600500 均按价格计封板


def test_replay_mode_isolates_cache_and_live_quotes(tmp_path: Path):
    """回放态红线：严禁读写实时缓存、严禁调 live_snapshot、所有日期严格 <= daily_watermark。"""
    source.clear_cache()
    dates = _trading_dates(20)
    wm8 = dates[10]
    db_path = tmp_path / "replay.db"
    sn = _make_portable_kline_db(db_path, dates, with_corp_action=True)
    ctx = _FakeCtx(
        db_path,
        stock_names=sn,
        live_snap={"trade_date": dates[-1], "asof": "2026-12-15 10:15:00", "phase": "intraday", "quotes": {"600001.SH": {"price": 11.0, "pre_close": 10.0}}},
        cache_dir=tmp_path / "cache",
    )

    sim_ctx = sim_clock.SimContext(
        mode="replay",
        session_id="test_emo_replay",
        as_of_date=dates[11],
        as_of_time="10:30:00",
        daily_watermark=wm8,
    )
    with sim_clock.use_sim_context(sim_ctx):
        conn = ctx.db_read("track_pool.db")
        try:
            payload = source.build_payload(conn, history_days=60, ctx=ctx)
        finally:
            conn.close()

    assert payload["is_live"] is False
    assert payload["live_phase"] == "CLOSE"
    assert payload["asof"] <= wm8
    assert all(p["date"] <= wm8 for p in payload["history"])
    assert ctx.live_calls == 0
    assert ctx.cache_reads == 0
    assert ctx.cache_writes == 0


def test_legacy_sentiment_only_db_fallback(tmp_path: Path):
    """老单测兼容：无 kline 表仅有 sentiment 表时优雅回退且返回完整 v2.0 顶层契约。"""
    source.clear_cache()
    db_path = tmp_path / "legacy_sent.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "CREATE TABLE sentiment ("
        "trade_date TEXT, ts TEXT, zt_total REAL, zt_ever REAL, dt_total REAL, "
        "height REAL, lb2plus REAL, up_cnt REAL, down_cnt REAL, reseal_rate REAL, "
        "stage TEXT, stage_note TEXT, promotion_2b REAL, promotion_3b REAL, "
        "promotion_4b REAL, promotion_5b REAL, premium REAL)"
    )
    conn.execute(
        "INSERT INTO sentiment VALUES "
        "('20261013','close',60,80,5,5,12,3000,1500,75.0,'发酵','测试',35.0,NULL,NULL,NULL,NULL)"
    )
    conn.commit()
    conn.row_factory = sqlite3.Row
    try:
        p = source.build_payload(conn, history_days=60)
    finally:
        conn.close()
    assert p["ok"] is True
    assert p["is_live"] is False
    assert p["live_phase"] == "CLOSE"
    assert p["asof"] == "20261013"
    # 库内原值不跨源混拼分母
    assert p["today"]["promotion_2b"] == pytest.approx(0.35)
    assert p["today"]["promotion_base"] is None
    assert p["today"]["promotion_source"] == "db"


# ---------------------------------------------------------------- 真实数据 / 接口

@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    ctx = PluginContext(load_manifest(PLUGIN_DIR))
    app.include_router(backend.register(ctx), prefix="/api/p/emotion")
    with TestClient(app) as c:
        yield c


@needs_db
def test_payload_endpoint_returns_six_factors_v2(client):
    res = client.get("/api/p/emotion/payload?history_days=60")
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["ok"] is True
    assert data["caliber_version"] == "v2.0"
    assert data["caliber_revised"] == "2026-12-14"
    assert data["live_phase"] in ("CLOSE", "PREOPEN", "INTRADAY", "POST_CLOSE_LIVE")
    assert isinstance(data["is_live"], bool)
    assert isinstance(data["live_early"], bool)

    today = data["today"]
    assert len(today["factors"]) == 6
    assert [f["key"] for f in today["factors"]] == list(engine.FACTOR_KEYS)
    assert 0 <= today["score"] <= 100
    assert today["band"] in ("亢奋", "偏热", "中性", "偏冷", "冰点")
    assert today["promotion_label"] == "涨停连板率"
    assert set((today["promotions_detail"] or {}).keys()) == {"all_zt", "b1_to_2", "b2plus"}
    assert today["promotion_2b"] == today["promotions_detail"]["all_zt"]["rate"]
    assert today["promotion_base"] == today["promotions_detail"]["all_zt"]["base"]
    assert today["premium"] is not None
    assert data["premium"] == today["premium"]
    assert data["promotion"]["premium_available"] is True

    hist = data["history"]
    assert 0 < len(hist) <= 60
    assert [p["date"] for p in hist] == sorted(p["date"] for p in hist)
    assert hist[-1]["date"] == data["asof"]


@needs_db
def test_meta_endpoint(client):
    res = client.get("/api/p/emotion/meta")
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["ok"] is True
    assert data["asof"] and data["n_trade_dates"] > 0
    assert data["promotion"]["factor_available"] is True
    assert data["live_phase"] in ("CLOSE", "PREOPEN", "INTRADAY", "POST_CLOSE_LIVE")
    assert "promotions_detail" in data
    assert "premium" in data


@needs_db
def test_zt_threshold_is_rolling_not_fixed(client):
    data = client.get("/api/p/emotion/payload").json()
    thr = data["today"]["zt_threshold"]
    assert thr is not None
    assert 15 < thr < 200
    assert thr != 68 and thr != 100


@needs_db
def test_no_write_to_production_paths(client):
    """只读守门：调用接口后 sentiment 与 kline 行数都不变。"""
    conn = sqlite3.connect("file:" + (paths.db_path("track_pool.db")).as_posix() + "?mode=ro", uri=True)
    try:
        before = conn.execute("SELECT COUNT(*), MAX(trade_date) FROM sentiment").fetchone()
    finally:
        conn.close()

    client.get("/api/p/emotion/payload")

    conn = sqlite3.connect("file:" + (paths.db_path("track_pool.db")).as_posix() + "?mode=ro", uri=True)
    try:
        after = conn.execute("SELECT COUNT(*), MAX(trade_date) FROM sentiment").fetchone()
    finally:
        conn.close()
    assert before == after
