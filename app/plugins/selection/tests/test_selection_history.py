# -*- coding: utf-8 -*-
"""selection 多期历史快照切换、入选基准价/至今累计涨幅与 SimReplay 防剧透后端单测。"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import sim_clock  # noqa: E402
from app.plugins.selection import backend as B  # noqa: E402


class _HistQuotes:
    def __init__(self, trade_date: str, quotes_map: Dict[str, Dict[str, Any]], bars_map: Dict[str, List[tuple]]) -> None:
        self.trade_date = trade_date
        self.quotes_map = quotes_map
        self.bars_map = bars_map

    def normalize(self, code: str) -> str:
        c6 = code.split(".")[0]
        sfx = code.split(".")[1].lower() if "." in code else ("sh" if c6[:1] in "659" else "sz")
        return f"{sfx}{c6}"

    def live_snapshot(self, codes=None, **kwargs: Any) -> Dict[str, Any]:
        return {
            "trade_date": self.trade_date,
            "asof": f"{self.trade_date[:4]}-{self.trade_date[4:6]}-{self.trade_date[6:8]} 15:00:00",
            "phase": "post_close",
            "frozen_close": True,
            "quotes": dict(self.quotes_map),
        }

    def daily_bars(self, glb: str, count: int = 60) -> List[Any]:
        return [SimpleNamespace(date=d, close=cl, volume_lots=vol) for d, cl, vol in self.bars_map.get(glb, ())]


class _HistCtx:
    def __init__(self, tmp_path: Path, panels: Dict[str, Any], quotes: Any) -> None:
        self._panels = panels
        self.quotes = quotes
        self.sim = sim_clock
        self.data_dir = tmp_path / "selection_out"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.panel_history_dir = tmp_path / "panel_history"
        self.panel_history_dir.mkdir(parents=True, exist_ok=True)
        self._outputs: Dict[str, Any] = {}

    def panel_json(self, name: str) -> Dict[str, Any]:
        if name not in self._panels:
            raise FileNotFoundError(name)
        return self._panels[name]

    def output_read(self, plugin_id: str, key: str, default: Any = None) -> Any:
        if plugin_id == "selection" and key in self._outputs:
            return self._outputs[key]
        fp = self.data_dir / f"{key}.json"
        return json.loads(fp.read_text(encoding="utf-8")) if fp.is_file() else default

    def output_write(self, key: str, payload: Any) -> None:
        self._outputs[key] = payload
        (self.data_dir / f"{key}.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def db_read(self, name: str) -> Any:
        raise FileNotFoundError(name)


def _build_fixture(tmp_path: Path) -> _HistCtx:
    hist_20261211 = {
        "date": "2026-12-11",
        "meta": {"signal_date": "2026-12-11", "generated_at": "2026-12-11 18:05:00"},
        "stats": {"hits": 3, "groups": 1, "scored": 3},
        "groups": [{
            "key": "B1", "name": "B1", "count": 3, "clean_count": 3,
            "rows": [
                {"code": "600001.SH", "code6": "600001", "name": "上涨龙头", "close": 10.0, "pct": 2.0},
                {"code": "600002.SH", "code6": "600002", "name": "停牌样本", "close": 20.0, "pct": 0.5},
                {"code": "300003.SZ", "code6": "300003", "name": "缺价样本", "close": None, "pct": -1.0},
            ],
        }],
    }
    d11_dir = tmp_path / "panel_history" / "20261211"
    d11_dir.mkdir(parents=True, exist_ok=True)
    (d11_dir / "selection_latest.json.gz").write_bytes(gzip.compress(json.dumps(hist_20261211).encode("utf-8")))

    panels = {
        "selection_latest": {
            "date": "2026-12-24",
            "meta": {"signal_date": "2026-12-24", "generated_at": "2026-12-24 18:05:00", "live_phase": "post_close_solidified"},
            "stats": {"hits": 2, "groups": 1, "scored": 2},
            "board_map": {"600001": {"ind": ["半导体"], "ind_codes": ["881121.TI"], "con": ["AI芯片"]}},
            "groups": [{
                "key": "B1", "name": "B1", "count": 2, "clean_count": 2,
                "rows": [
                    {"code": "600001.SH", "code6": "600001", "name": "上涨龙头", "close": 12.5, "pct": 4.2},
                    {"code": "600002.SH", "code6": "600002", "name": "停牌样本", "close": 20.0, "pct": 0.0, "suspended": True},
                ],
            }],
        },
        "watchlist": {
            "groups": [{"id": "sel_1218", "name": "1218", "kind": "stock"}],
            "items": [{"code": "600001.SH", "name": "上涨龙头", "kind": "stock", "group": "sel_1218", "added_at": "2026-12-18 18:00"}],
        },
    }
    quotes = _HistQuotes(
        trade_date="20261224",
        quotes_map={
            "600001.SH": {"code": "600001.SH", "price": 12.5, "pre_close": 12.0, "pct": 4.17, "volume": 50000.0, "amount": 6e7},
            "600002.SH": {"code": "600002.SH", "price": 20.0, "pre_close": 20.0, "pct": 0.0, "suspended": True, "volume": 0.0, "amount": 0.0},
        },
        bars_map={
            "sh600001": [("20261211", 10.0, 1000.0), ("20261215", 11.0, 1200.0), ("20261218", 11.5, 1300.0), ("20261224", 12.5, 1500.0)],
            "sh600002": [("20261211", 20.0, 800.0), ("20261215", 19.0, 900.0)],
        },
    )
    return _HistCtx(tmp_path, panels, quotes)


def test_discover_periods_and_historical_since_pct_with_suspended_null(tmp_path: Path) -> None:
    ctx = _build_fixture(tmp_path)
    latest = B.build_selection(ctx)
    p_dates = [p["date"] for p in latest["meta"]["periods"]]
    assert p_dates == ["2026-12-24", "2026-12-18", "2026-12-11"]
    assert latest["meta"]["is_latest_period"] is True
    assert (ctx.data_dir / "hist_20261224.json").is_file(), "实盘盘后快照应自动沉淀至受控输出归档"

    # 切换查看 2026-12-11 历史快照：600001 入选价 10.0 -> 现价 12.5 => +25.00%；停牌 600002 与缺价 300003 必须为 None 而非 0%
    h11 = B.build_selection(ctx, date="2026-12-11")
    assert h11["meta"]["active_date"] == "2026-12-11"
    assert h11["meta"]["is_latest_period"] is False
    rows = {r["code"]: r for r in h11["groups"][0]["rows"]}
    assert rows["600001.SH"]["entry_date"] == "2026-12-11"
    assert rows["600001.SH"]["entry_price"] == 10.0
    assert rows["600001.SH"]["curr_price"] == 12.5
    assert rows["600001.SH"]["since_pct"] == 25.0

    assert rows["600002.SH"]["entry_price"] == 20.0
    assert rows["600002.SH"]["curr_price"] is None
    assert rows["600002.SH"]["since_pct"] is None, "停牌标的累计涨幅必须为 None（前端显 — 而非 0%）"

    assert rows["300003.SZ"]["entry_price"] is None
    assert rows["300003.SZ"]["since_pct"] is None, "缺入选基准价标的累计涨幅必须为 None"

    # 切换查看 2026-12-18 历史选股池归档：自动从 daily_bars 提取 12-18 入选收盘价 11.5 -> 12.5 => +8.70%
    h18 = B.build_selection(ctx, date="2026-12-18")
    assert h18["meta"]["period_kind"] == "pool"
    r18 = h18["groups"][0]["rows"][0]
    assert r18["entry_price"] == 11.5
    assert r18["curr_price"] == 12.5
    assert r18["since_pct"] == 8.7


def test_sim_replay_blocks_future_periods_and_truncates_since_pct_to_replay_date(tmp_path: Path) -> None:
    ctx = _build_fixture(tmp_path)
    # 将回放水线定在 2026-12-15，行情快照也对应回放日 2026-12-15（600001 当日价 11.0，绝不是未来 12-24 的 12.5）
    ctx.quotes = _HistQuotes(
        trade_date="20261215",
        quotes_map={"600001.SH": {"code": "600001.SH", "price": 11.0, "pre_close": 10.8, "pct": 1.85, "volume": 30000.0, "amount": 3.3e7}},
        bars_map=ctx.quotes.bars_map,
    )
    sc = sim_clock.SimContext(mode="replay", session_id="rep_hist", as_of_date="20261215", as_of_time="15:00:00")
    with sim_clock.use_sim_context(sc):
        # 1) 默认请求自动拦截 2026-12-24 与 2026-12-18 未来期次，回退到 <= 2026-12-15 的最新期次 2026-12-11
        cur = B.build_selection(ctx)
        assert [p["date"] for p in cur["meta"]["periods"]] == ["2026-12-11"]
        assert cur["meta"]["active_date"] == "2026-12-11"
        assert cur["meta"]["price_cutoff"] == "2026-12-15"
        tk = cur["meta"]["tracking"]["600001.SH"]
        assert tk["entry_price"] == 10.0
        assert tk["curr_price"] == 11.0
        assert tk["since_pct"] == 10.0, "回放态累计涨幅必须严格截断在回放日 11.0 (+10.0%)，绝不泄露未来 12.5 (+25.0%)"

        # 2) 即使显式传 ?date=2026-12-24 试图偷看未来期次，也必须被防剧透强行截断到 2026-12-11
        sneak = B.build_selection(ctx, date="2026-12-24")
        assert sneak["meta"]["active_date"] == "2026-12-11"
        assert sneak["meta"]["replay_clamped_from"] == "2026-12-24"
        r_sneak = {r["code"]: r for r in sneak["groups"][0]["rows"]}["600001.SH"]
        assert r_sneak["curr_price"] == 11.0 and r_sneak["since_pct"] == 10.0

    # 3) 若回放水线早于所有可用快照（2026-12-01），必须拦截未来快照并返回防剧透提示，零未来数据泄露
    sc_early = sim_clock.SimContext(mode="replay", session_id="rep_early", as_of_date="20261201", as_of_time="15:00:00")
    with sim_clock.use_sim_context(sc_early):
        early = B.build_selection(ctx)
        assert early.get("error")
        assert early["groups"] == []
        assert early["meta"]["periods"] == []

    # 4) 回归：回放态下缺失 trade_date 的实时快照不得穿透防剧透门禁
    ctx.quotes = _HistQuotes(
        trade_date="",
        quotes_map={"600001.SH": {"code": "600001.SH", "price": 99.0, "pre_close": 12.0, "pct": 725.0, "volume": 50000.0, "amount": 6e7}},
        bars_map=ctx.quotes.bars_map,
    )
    with sim_clock.use_sim_context(sc):
        no_td = B.build_selection(ctx, date="2026-12-11")
        tk_nt = no_td["meta"]["tracking"]["600001.SH"]
        assert tk_nt["curr_price"] == 10.0
        assert tk_nt["since_pct"] == 0.0, "缺失 trade_date 的快照在回放态必须被拒用，不得采用 99.0 未来价"
