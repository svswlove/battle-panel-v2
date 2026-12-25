# -*- coding: utf-8 -*-
"""多指数龙队穿透率只读接口与契约单测（覆盖路由 200、缺文件降级、sim 回放水线无泄露、C 级诚实口径与 arch_guard 零违规）。"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Optional

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import arch_guard  # noqa: E402
from app.plugins.intraday import backend, penetration_intraday, penetration_view  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]


class _FakeClock:
    def __init__(self, postclose: bool = True) -> None:
        self._postclose = postclose

    def postclose(self) -> bool:
        return self._postclose


class _FakeSim:
    def __init__(self, replay: bool = False, watermark8: str = "") -> None:
        self._replay = replay
        self._wm = watermark8

    def is_replay(self) -> bool:
        return self._replay

    def daily_watermark(self) -> str:
        return self._wm


class _FakeQuotes:
    def __init__(self, qmap: Optional[Dict[str, Any]] = None, error: Optional[Exception] = None) -> None:
        self._qmap = qmap or {}
        self._error = error

    def live_quotes_map(self, codes, **_kw) -> Dict[str, Any]:
        if self._error is not None:
            raise self._error
        return {c: self._qmap[c] for c in codes if c in self._qmap}


class _FakeCtx:
    def __init__(
        self,
        data_dir: Path,
        *,
        postclose: bool = True,
        sim_replay: bool = False,
        watermark8: str = "",
        quotes: Any = None,
        panel_docs: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.data_dir = data_dir
        self.manifest = SimpleNamespace(panel_read=("amv_live_sector_track", "etf_snapshot_latest"))
        self.trade_clock = _FakeClock(postclose=postclose)
        self.sim = _FakeSim(replay=sim_replay, watermark8=watermark8)
        self.quotes = quotes if quotes is not None else _FakeQuotes()
        self._panel_docs = panel_docs or {}

    def panel_json(self, name: str) -> Any:
        if name not in self._panel_docs:
            raise FileNotFoundError(name)
        return self._panel_docs[name]


def _client(ctx: _FakeCtx) -> TestClient:
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/intraday")
    return TestClient(app)


def _sample_artifact() -> Dict[str, Any]:
    return {
        "ok": True,
        "available": True,
        "schema": 1,
        "meta": {
            "as_of": "2026-12-14",
            "generated_at": "2026-12-15 15:40:00",
            "range_start": "2023-12-01",
            "range_end": "2026-12-14",
            "trading_days": 4,
            "share_release_note": "盘后22:00放数",
            "registry_version": "1.0.0",
            "holdings_report_anchor": "2025年报",
            "next_audit_window": "2027-01下旬",
            "sim_replay": False,
            "watermark8": "",
        },
        "order": ["all_a", "000300.SH", "399006.SZ"],
        "indices": {
            "all_a": {
                "id": "all_a",
                "name": "全A龙队宽基",
                "short_name": "全A",
                "index_code": "880008.SH",
                "precision_grade": "B",
                "precision_note": "10大龙队宽基汇总",
                "div_ff": None,
                "div_adj": None,
                "etf_count": 110,
                "sh_count": 66,
                "sz_count": 44,
                "sh_share_pct": 75.0,
                "alt_label": "含中证A500广义宽基",
                "latest": {
                    "date": "2026-12-14",
                    "pen_pct": 3.25,
                    "chg_1d_pp": 0.05,
                    "chg_5d_pp": None,
                    "chg_20d_pp": None,
                    "pen_sh_pct": 2.44,
                    "pen_alt_pct": 3.71,
                    "aum_yi": 14300.0,
                    "sh_aum_yi": 10725.0,
                    "sz_aum_yi": 3575.0,
                    "denom_yi": 440000.0,
                    "index_close": 1261.8,
                    "max_3y": {"val": 3.25, "date": "2026-12-14"},
                    "min_3y": {"val": 3.00, "date": "2026-12-10"},
                    "pctile_3y": 100.0,
                },
                "style_breakdown": [
                    {"key": "large", "label": "大盘蓝筹", "aum_yi": 7000.0, "share_pct": 48.95, "chg_1d_yi": 10.0, "chg_5d_yi": 20.0, "indices": ["沪深300"]},
                ],
                "series": [
                    {"d": "2026-12-10", "p": 3.00, "p_sh": 2.25, "p_alt": 3.45, "aum": 13200.0, "idx": 1250.0, "src": "dual_official", "anchor": False},
                    {"d": "2026-12-11", "p": 3.10, "p_sh": 2.32, "p_alt": 3.55, "aum": 13640.0, "idx": 1255.0, "src": "dual_official", "anchor": False},
                    {"d": "2026-12-12", "p": 3.20, "p_sh": 2.40, "p_alt": 3.66, "aum": 14080.0, "idx": 1260.0, "src": "dual_official", "anchor": False},
                    {"d": "2026-12-14", "p": 3.25, "p_sh": 2.44, "p_alt": 3.71, "aum": 14300.0, "idx": 1261.8, "src": "dual_official", "anchor": False},
                ],
                "l2_proxy": None,
                "top_etfs": [],
            },
            "000300.SH": {
                "id": "000300.SH",
                "name": "沪深300",
                "short_name": "沪深300",
                "index_code": "000300.SH",
                "precision_grade": "B",
                "precision_note": "沪深混合",
                "div_ff": 51.7305,
                "div_adj": 55.1938,
                "etf_count": 25,
                "sh_count": 19,
                "sz_count": 6,
                "sh_share_pct": 83.5,
                "alt_label": "成分复算分母(Z哥口径)",
                "latest": {
                    "date": "2026-12-14",
                    "pen_pct": 2.96,
                    "chg_1d_pp": 0.02,
                    "chg_5d_pp": None,
                    "chg_20d_pp": None,
                    "pen_sh_pct": 2.47,
                    "pen_alt_pct": 2.78,
                    "aum_yi": 6128.0,
                    "sh_aum_yi": 5118.0,
                    "sz_aum_yi": 1010.0,
                    "denom_yi": 206831.0,
                    "index_close": 3998.25,
                    "max_3y": {"val": 2.96, "date": "2026-12-14"},
                    "min_3y": {"val": 2.84, "date": "2026-11-30"},
                    "pctile_3y": 100.0,
                },
                "style_breakdown": None,
                "series": [
                    {"d": "2026-11-30", "p": 2.84, "p_sh": 2.35, "p_alt": 2.66, "aum": 6042.6, "idx": 4114.32, "src": "sse_plus_sz_mv_ratio", "anchor": False},
                    {"d": "2026-12-11", "p": 2.94, "p_sh": 2.45, "p_alt": 2.76, "aum": 6080.0, "idx": 3990.0, "src": "dual_official", "anchor": False},
                    {"d": "2026-12-14", "p": 2.96, "p_sh": 2.47, "p_alt": 2.78, "aum": 6128.0, "idx": 3998.25, "src": "dual_official", "anchor": False},
                ],
                "l2_proxy": None,
                "top_etfs": [],
            },
            "399006.SZ": {
                "id": "399006.SZ",
                "name": "创业板指",
                "short_name": "创业板",
                "index_code": "399006.SZ",
                "precision_grade": "C",
                "precision_note": "纯深市：严禁伪造历史日频份额",
                "div_ff": 18.1844,
                "div_adj": 18.1844,
                "etf_count": 14,
                "sh_count": 0,
                "sz_count": 14,
                "sh_share_pct": 0.0,
                "alt_label": None,
                "latest": {
                    "date": "2026-12-14",
                    "pen_pct": 4.58,
                    "chg_1d_pp": 0.03,
                    "chg_5d_pp": None,
                    "chg_20d_pp": None,
                    "pen_sh_pct": None,
                    "pen_alt_pct": None,
                    "aum_yi": 1935.9,
                    "sh_aum_yi": 0.0,
                    "sz_aum_yi": 1935.9,
                    "denom_yi": 42235.9,
                    "index_close": 2322.64,
                    "max_3y": {"val": 4.58, "date": "2026-12-14"},
                    "min_3y": {"val": 4.10, "date": "2026-09-30"},
                    "pctile_3y": 100.0,
                },
                "style_breakdown": None,
                "series": [
                    {"d": "2026-09-30", "p": 4.10, "p_sh": None, "p_alt": None, "aum": 1700.0, "idx": 2280.0, "src": "quarterly_anchor", "anchor": True},
                    {"d": "2026-12-10", "p": 4.55, "p_sh": None, "p_alt": None, "aum": 1920.0, "idx": 2320.0, "src": "official_szse", "anchor": False},
                    {"d": "2026-12-14", "p": 4.58, "p_sh": None, "p_alt": None, "aum": 1935.9, "idx": 2322.64, "src": "official_szse", "anchor": False},
                ],
                "l2_proxy": {
                    "code": "159915",
                    "name": "创业板ETF易方达",
                    "note": "L2 proxy",
                    "series": [
                        {"d": "2026-12-10", "main_yi": 1.2, "zc_pct": 5.0, "cum_yi": 1.2},
                        {"d": "2026-12-14", "main_yi": -0.5, "zc_pct": -2.1, "cum_yi": 0.7},
                    ],
                },
                "top_etfs": [],
            },
        },
        "sentinel": {
            "as_of": "2026-12-14",
            "watch_indices": [{"id": "000510.CSI", "name": "中证A500", "pen_pct": 0.88, "aum_yi": 2035.7}],
            "anomalies": [],
            "excluded_indices": [{"code": "899050.BJ", "name": "北证50", "reason": "无成熟场内ETF"}],
            "governance_notes": ["L1/L2/L3"],
        },
        "volume_baselines": {
            "as_of": "2026-12-14",
            "window_days": 20,
            "indices": [
                {
                    "id": "000300.SH",
                    "short_name": "沪深300",
                    "tier": "core",
                    "avg20_yi": 100.0,
                    "etfs": [
                        {"code": "510300", "ts_code": "510300.SH", "name": "沪深300ETF华泰柏", "avg20_yi": 60.0, "huijin_core": True},
                        {"code": "510310", "ts_code": "510310.SH", "name": "沪深300ETF易方达", "avg20_yi": 40.0, "huijin_core": True},
                    ],
                },
                {
                    "id": "000016.SH",
                    "short_name": "上证50",
                    "tier": "core",
                    "avg20_yi": 30.0,
                    "etfs": [
                        {"code": "510050", "ts_code": "510050.SH", "name": "上证50ETF华夏", "avg20_yi": 30.0, "huijin_core": True},
                    ],
                },
            ],
        },
        "live": {"available": False, "asof": "", "note": "", "etfs": []},
    }


def test_penetration_route_200(tmp_path: Path) -> None:
    penetration_view.clear_cache()
    (tmp_path / penetration_view.ARTIFACT).write_text(
        json.dumps(_sample_artifact(), ensure_ascii=False), encoding="utf-8"
    )
    res = _client(_FakeCtx(tmp_path)).get("/api/p/intraday/penetration")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True and body["available"] is True and body["schema"] == 1
    assert body["order"] == ["all_a", "000300.SH", "399006.SZ"]
    assert body["indices"]["000300.SH"]["latest"]["pen_pct"] == pytest.approx(2.96)
    assert body["meta"]["sim_replay"] is False
    assert "/api/p/intraday/penetration" in backend.DATA_SOURCES


def test_penetration_missing_file_graceful(tmp_path: Path) -> None:
    penetration_view.clear_cache()
    res = _client(_FakeCtx(tmp_path)).get("/api/p/intraday/penetration")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True and body["available"] is False
    assert "backfill" in body["reason"]


def test_penetration_corrupt_file_graceful(tmp_path: Path) -> None:
    penetration_view.clear_cache()
    (tmp_path / penetration_view.ARTIFACT).write_text("{bad json", encoding="utf-8")
    res = _client(_FakeCtx(tmp_path)).get("/api/p/intraday/penetration")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is False and body["available"] is False


def test_penetration_sim_watermark_no_leak(tmp_path: Path) -> None:
    penetration_view.clear_cache()
    (tmp_path / penetration_view.ARTIFACT).write_text(
        json.dumps(_sample_artifact(), ensure_ascii=False), encoding="utf-8"
    )
    ctx = _FakeCtx(tmp_path, sim_replay=True, watermark8="20261211", postclose=False)
    res = _client(ctx).get("/api/p/intraday/penetration")
    assert res.status_code == 200
    body = res.json()
    assert body["meta"]["sim_replay"] is True
    assert body["meta"]["watermark8"] == "20261211"
    assert body["meta"]["as_of"] == "2026-12-11"
    # 严禁泄露 2026-12-12 / 2026-12-14
    for idx_id, item in body["indices"].items():
        for pt in item["series"]:
            assert pt["d"] <= "2026-12-11", f"{idx_id} leaked future date {pt['d']}"
        if item.get("l2_proxy"):
            for pt in item["l2_proxy"]["series"]:
                assert pt["d"] <= "2026-12-11", "l2_proxy leaked future date"
    assert body["indices"]["all_a"]["latest"]["date"] == "2026-12-11"
    assert body["indices"]["all_a"]["latest"]["pen_pct"] == pytest.approx(3.10)
    assert body["live"]["available"] is False


def test_penetration_review_date_param(tmp_path: Path) -> None:
    penetration_view.clear_cache()
    (tmp_path / penetration_view.ARTIFACT).write_text(
        json.dumps(_sample_artifact(), ensure_ascii=False), encoding="utf-8"
    )
    res = _client(_FakeCtx(tmp_path)).get("/api/p/intraday/penetration?date=20261210")
    assert res.status_code == 200
    body = res.json()
    assert body["meta"]["as_of"] == "2026-12-10"
    assert len(body["indices"]["all_a"]["series"]) == 1
    assert body["indices"]["399006.SZ"]["latest"]["date"] == "2026-12-10"


def test_penetration_intraday_live_overlay(tmp_path: Path) -> None:
    penetration_view.clear_cache()
    (tmp_path / penetration_view.ARTIFACT).write_text(
        json.dumps(_sample_artifact(), ensure_ascii=False), encoding="utf-8"
    )
    quotes = _FakeQuotes({
        "510300.SH": {"name": "沪深300ETF", "price": 4.10, "pct": 0.74, "amount": 2.5e9, "asof": "2026-12-15 10:30:00"},
    })
    ctx = _FakeCtx(tmp_path, postclose=False, quotes=quotes)
    body = _client(ctx).get("/api/p/intraday/penetration").json()
    assert body["live"]["available"] is True
    assert body["live"]["etfs"][0]["code"] == "510300"
    assert body["live"]["etfs"][0]["amount_yi"] == pytest.approx(25.0)


def test_intraday_volume_surge_u_curve_and_resonance() -> None:
    """盘中 10:00（成交进度 22%）双只沪深300 ETF 同步放量，应触发强放量 + 共振 + 护盘特征。"""
    penetration_view.clear_cache()
    doc = _sample_artifact()
    now_1000 = dt.datetime(2026, 12, 15, 10, 0, 0)
    assert penetration_view._a_share_volume_progress(now_1000) == pytest.approx(0.22, abs=1e-3)
    live_q = {
        "510300.SH": {"name": "沪深300ETF华泰柏", "price": 3.98, "pct": -0.65, "amount": 32.0e8, "asof": "2026-12-15 10:00:00"},
        "510310.SH": {"name": "沪深300ETF易方达", "price": 3.95, "pct": -0.55, "amount": 20.0e8, "asof": "2026-12-15 10:00:00"},
        "510050.SH": {"name": "上证50ETF华夏", "price": 2.78, "pct": -0.10, "amount": 4.0e8, "asof": "2026-12-15 10:00:00"},
    }
    res = penetration_view.detect_index_volume_surges(
        doc, live_q, None, is_postclose=False, now_dt=now_1000
    )
    assert res["mode"] == "live" and res["asof"] == "10:00"
    assert len(res["items"]) == 1
    it = res["items"][0]
    assert it["index_id"] == "000300.SH"
    assert it["level"] == "high" and it["badge"] == "强放量"
    assert it["resonant_count"] == 2
    assert it["direction_tag"] == "护盘特征"
    assert it["idx_ratio"] >= 2.0


def test_postclose_snapshot_volume_and_tail30_surges(tmp_path: Path) -> None:
    """盘后收盘定格态通过 etf_snapshot_latest 识别单只集中放量与尾盘 30m 集中放量。"""
    penetration_view.clear_cache()
    (tmp_path / penetration_view.ARTIFACT).write_text(
        json.dumps(_sample_artifact(), ensure_ascii=False), encoding="utf-8"
    )
    snap = {
        "date": "20261215",
        "rows": [
            {"code": "sh510300", "name": "沪深300ETF华泰", "amount": 132.0e8, "avg20_amount": 60.0e8, "ratio": 2.2, "tail30_ratio": 0.11, "pct": 0.62},
            {"code": "sh510310", "name": "沪深300ETF易方", "amount": 32.0e8, "avg20_amount": 40.0e8, "ratio": 0.8, "tail30_ratio": 0.08, "pct": 0.58},
            {"code": "sh510050", "name": "上证50ETF华夏", "amount": 15.0e8, "avg20_amount": 30.0e8, "ratio": 0.5, "tail30_ratio": 0.24, "pct": -0.55},
        ],
    }
    ctx = _FakeCtx(tmp_path, postclose=True, panel_docs={"etf_snapshot_latest": snap})
    body = _client(ctx).get("/api/p/intraday/penetration").json()
    vs = body["sentinel"]["volume_surges"]
    assert vs["mode"] == "postclose" and vs["asof"] == "2026-12-15"
    by_id = {x["index_id"]: x for x in vs["items"]}
    assert "000300.SH" in by_id and by_id["000300.SH"]["badge"] == "集中放量"
    assert "000016.SH" in by_id and by_id["000016.SH"]["badge"] == "尾盘集中"

    # 回放态严禁泄露当日收盘放量
    ctx_replay = _FakeCtx(tmp_path, postclose=True, sim_replay=True, watermark8="20261211", panel_docs={"etf_snapshot_latest": snap})
    body_r = _client(ctx_replay).get("/api/p/intraday/penetration").json()
    assert body_r["sentinel"]["volume_surges"]["mode"] == "historical"
    assert body_r["sentinel"]["volume_surges"]["items"] == []


def test_real_artifact_dual_exchange_official_daily_integrity() -> None:
    """检查真实产物（若已生成）的 7 大视图均已升级为全 3 年 A 级双所官档日频（含创业板 15 只 ETF）。"""
    real_path = ROOT.parents[1] / "data" / "panel_v2" / "intraday" / penetration_view.ARTIFACT
    if not real_path.is_file():
        pytest.skip("真实产物尚未生成")
    doc = json.loads(real_path.read_text(encoding="utf-8"))
    for idx_id in doc["order"]:
        it = doc["indices"][idx_id]
        assert it["precision_grade"] == "A", f"{idx_id} 应为 A 级双所官档"
        assert len(it["series"]) >= 700, f"{idx_id} 序列长度异常({len(it['series'])})"
    cyb = doc["indices"]["399006.SZ"]
    assert cyb["etf_count"] == 15
    assert all(pt["anchor"] is False and pt["src"] == "official_szse" for pt in cyb["series"])


def test_arch_guard_zero_violations_for_penetration() -> None:
    """penetration_view.py、penetration_intraday.py 与 backend.py 必须严格零 R1–R6 架构违规。"""
    manifest = json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8"))
    declared = arch_guard._extract_declared_targets(manifest)
    for fname in ("penetration_view.py", "penetration_intraday.py", "backend.py"):
        src = (PLUGIN_DIR / fname).read_text(encoding="utf-8")
        hits = arch_guard.scan_plugin_source(
            src, f"app/plugins/intraday/{fname}", "intraday", declared, {"intraday", "thermometer"}
        )
        assert not hits, f"{fname} 命中 arch_guard 违规：{hits}"


class _FakeBarObj:
    def __init__(self, d8: str, hhmm: str, close: float, amount: float) -> None:
        self.time = dt.datetime.strptime(f"{d8} {hhmm}", "%Y%m%d %H:%M")
        self.close = close
        self.amount = amount


class _FakeMinuteQuotes(_FakeQuotes):
    def __init__(self, days_map: Optional[Dict[str, Dict[str, Any]]] = None, hist_map: Optional[Dict[str, Any]] = None) -> None:
        super().__init__()
        self._days_map = days_map or {}
        self._hist_map = hist_map or {}

    def minute_bars(self, glb: str, count: int = 241):
        dmap = self._days_map.get(glb) or {}
        if not dmap:
            return []
        latest = sorted(dmap.keys())[-1]
        return list(dmap[latest])

    def minute_bars_days(self, glb: str, days: int = 5):
        dmap = self._days_map.get(glb) or {}
        keep = sorted(dmap.keys())[-days:]
        return {k: list(dmap[k]) for k in keep}

    def minute_bars_history(self, glb: str, date8: str):
        return list((self._hist_map.get(glb) or {}).get(date8) or [])


def _make_fake_intraday_days() -> Dict[str, Dict[str, Any]]:
    times = ["09:31", "09:32", "09:33", "09:34", "09:35"]
    days_map: Dict[str, Dict[str, Any]] = {}
    for glb in ("sh000300", "sh000016", "sh000905", "sh000852", "sh000688", "sz399006", "sh880008"):
        days_map[glb] = {
            "20261214": [_FakeBarObj("20261214", "15:00", 4000.0, 1e8)],
            "20261215": [_FakeBarObj("20261215", t, 3980.0 if t == "09:33" else 4004.0, 2e8) for t in times],
        }
    for glb in ("sh510300", "sh510050", "sh510500", "sh512100", "sh588000", "sz159915"):
        # 5 日基线：每分钟 0.20 亿；今日 09:33 脉冲放量 0.80 亿（4.0x）且相对指数正溢价
        days_map[glb] = {
            "20261211": [_FakeBarObj("20261211", t, 4.00, 0.20e8) for t in times],
            "20261214": [_FakeBarObj("20261214", t, 4.00, 0.20e8) for t in times],
            "20261215": [
                _FakeBarObj("20261215", t, 3.992 if t == "09:33" else 4.008, 0.80e8 if t == "09:33" else 0.20e8)
                for t in times
            ],
        }
    return days_map


def test_penetration_intraday_live_5d_baseline_and_surge(tmp_path: Path) -> None:
    """盘中追踪实盘路由返回 7 指数分时、严格剔除当日的 5 日同分基线、溢价差(bp)、四象限与时间轴。"""
    penetration_view.clear_cache()
    penetration_intraday.clear_cache()
    (tmp_path / penetration_view.ARTIFACT).write_text(
        json.dumps(_sample_artifact(), ensure_ascii=False), encoding="utf-8"
    )
    ctx = _FakeCtx(tmp_path, postclose=False, quotes=_FakeMinuteQuotes(_make_fake_intraday_days()))
    body = _client(ctx).get("/api/p/intraday/penetration-intraday").json()
    assert body["ok"] is True and body["available"] is True
    assert body["meta"]["date"] == "2026-12-15"
    assert body["meta"]["baseline_source"] == "5d_same_min"
    assert body["times"] == ["09:31", "09:32", "09:33", "09:34", "09:35"]
    assert set(body["order"]) == {"all_a", "000300.SH", "000016.SH", "000905.SH", "000852.SH", "000688.SH", "399006.SZ"}
    hs300 = body["indices"]["000300.SH"]
    bar_933 = hs300["bars"][2]
    assert bar_933["a"] == pytest.approx(0.8, abs=1e-3)
    # 5 日同分基线严格排除当日 0.80 亿，保持 0.20 亿 + 其余未给分钟线的默认 U 型基线之和
    assert bar_933["b"] < bar_933["a"]
    # 指数 3980/4000 = -0.50%，ETF 3.992/4.00 = -0.20% -> 相对正溢价 +30.0 bp
    assert bar_933["i"] == pytest.approx(-0.5, abs=0.02)
    assert bar_933["p"] == pytest.approx(30.0, abs=0.5)
    assert len(body["quadrants"]) == 4
    assert any(ev["t"] == "09:33" and ev["tag"] == "弱势放量" for ev in body["timeline"])
    # 验证单 ETF 分钟序列、较昨同期、放量分段与纯粹汇金穿透率榜（不含 A500 / 中证2000）
    etf_510300 = next(e for e in hs300["etfs"] if e["code"] == "510300")
    assert len(etf_510300["m_pct"]) == 5 and len(etf_510300["m_amt"]) == 5 and len(etf_510300["m_base"]) == 5
    assert etf_510300["surge_count"] == 1 and etf_510300["surge_segments"][0]["t0"] == "09:33"
    assert etf_510300["surge_segments"][0]["protect"] is True
    assert body["meta"]["prev_date"] == "2026-12-14"
    assert body["meta"]["prev_same_time_yi"] is not None and body["meta"]["prev_diff_pct"] > 0
    assert body["meta"]["surge_etf_count"] == 6 and body["meta"]["surge_segment_count"] == 6
    assert len(body["pulse_nodes"]) >= 1
    pr_ids = [it["id"] for it in body["pen_rank"]["items"]]
    assert "000510.CSI" not in pr_ids and "932000.CSI" not in pr_ids
    assert set(pr_ids) <= {"all_a", "000300.SH", "000016.SH", "000905.SH", "000852.SH", "000688.SH", "399006.SZ"}


def test_penetration_intraday_history_and_sim_replay_cutoff(tmp_path: Path) -> None:
    """历史复盘日走 minute_bars_history + U型基线；sim_replay 严格按 as_of_time 截断零前视。"""
    penetration_view.clear_cache()
    penetration_intraday.clear_cache()
    hist_map: Dict[str, Any] = {}
    for glb in ("sh000300", "sh000016", "sh000905", "sh000852", "sh000688", "sz399006", "sh880008", "sh510300"):
        hist_map[glb] = {
            "20261211": [
                {"t": "20261211 09:31", "c": 4.00, "amount": 0.5e8, "pc": 4.00},
                {"t": "20261211 09:32", "c": 4.02, "amount": 0.6e8, "pc": 4.00},
                {"t": "20261211 14:55", "c": 4.10, "amount": 2.5e8, "pc": 4.00},
            ]
        }

    class _ReplaySim(_FakeSim):
        def current(self):
            return SimpleNamespace(as_of_date="20261211", as_of_time="09:32:00")

    ctx = _FakeCtx(tmp_path, postclose=True, quotes=_FakeMinuteQuotes(hist_map=hist_map))
    ctx.sim = _ReplaySim(replay=True, watermark8="20261211")
    body = _client(ctx).get("/api/p/intraday/penetration-intraday?date=20261211").json()
    assert body["ok"] is True and body["available"] is True
    assert body["meta"]["sim_replay"] is True
    assert body["meta"]["baseline_source"] == "u_curve_avg20"
    assert body["times"][-1] == "09:32"
    assert "14:55" not in body["times"], "回放态严禁泄露截断时刻之后的分钟线"
    # 回放态切换到 T-1 已完结历史日可看全天，但传入未来日期必须严格钳制回 wm_d8
    hist_map["sh000300"]["20261210"] = [{"t": "20261210 14:55", "c": 3995.0, "amount": 0.4e8, "pc": 4000.0}]
    hist_map["sh510300"]["20261210"] = [{"t": "20261210 14:55", "c": 3.99, "amount": 0.3e8, "pc": 4.00}]
    hist_map["sh510300"]["20261214"] = [{"t": "20261214 14:55", "c": 4.25, "amount": 5.0e8, "pc": 4.00}]
    body_t_minus_1 = _client(ctx).get("/api/p/intraday/penetration-intraday?date=20261210").json()
    assert body_t_minus_1["meta"]["date"] == "2026-12-10" and body_t_minus_1["times"][-1] == "14:55"
    body_future = _client(ctx).get("/api/p/intraday/penetration-intraday?date=20261214").json()
    assert body_future["meta"]["date"] == "2026-12-11" and body_future["times"][-1] == "09:32"

    # 缺行情时优雅降级不 500
    penetration_intraday.clear_cache()
    ctx_empty = _FakeCtx(tmp_path, postclose=True, quotes=_FakeMinuteQuotes())
    body_empty = _client(ctx_empty).get("/api/p/intraday/penetration-intraday").json()
    assert body_empty["ok"] is True and body_empty["available"] is False


def test_penetration_intraday_preopen_reason_and_cache_cap(tmp_path: Path) -> None:
    """回放态开盘前（<09:31）返回友好提示，且 _RESP_CACHE 严格受 _RESP_CACHE_MAX 上限淘汰。"""
    penetration_view.clear_cache()
    penetration_intraday.clear_cache()

    class _PreOpenSim(_FakeSim):
        def current(self):
            return SimpleNamespace(as_of_date="20261211", as_of_time="09:20:00")

    ctx_pre = _FakeCtx(tmp_path, postclose=True, quotes=_FakeMinuteQuotes())
    ctx_pre.sim = _PreOpenSim(replay=True, watermark8="20261211")
    body_pre = _client(ctx_pre).get("/api/p/intraday/penetration-intraday").json()
    assert body_pre["ok"] is True and body_pre["available"] is False
    assert "尚未开盘" in body_pre["reason"] and "09:20" in body_pre["reason"]

    # 预填满 _RESP_CACHE，再写入 1 条时必须淘汰最旧项，总量不超 _RESP_CACHE_MAX
    penetration_intraday.clear_cache()
    for i in range(penetration_intraday._RESP_CACHE_MAX):
        penetration_intraday._RESP_CACHE[f"old_{i}"] = (1000.0 + i, {"ok": True})
    hist_map = {
        glb: {"20261211": [{"t": "20261211 09:31", "c": 4.0, "amount": 0.5e8, "pc": 4.0}]}
        for glb in ("sh000300", "sh000016", "sh000905", "sh000852", "sh000688", "sz399006", "sh880008", "sh510300")
    }
    ctx_ok = _FakeCtx(tmp_path, postclose=True, quotes=_FakeMinuteQuotes(hist_map=hist_map))
    res = penetration_intraday.build_penetration_intraday_response(
        ctx_ok, sim_replay=True, as_of_date="20261211", as_of_time="09:31:00"
    )
    assert res["ok"] is True and res["available"] is True
    assert len(penetration_intraday._RESP_CACHE) <= penetration_intraday._RESP_CACHE_MAX
    assert "old_0" not in penetration_intraday._RESP_CACHE

