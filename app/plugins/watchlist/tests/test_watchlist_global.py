# -*- coding: utf-8 -*-
"""watchlist 外盘指数（美日韩及扩展代码）全闭环单测：add -> state -> quotes -> remove + 回放封存。"""
from __future__ import annotations

import json
import sys
import types
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.plugins.watchlist import backend  # noqa: E402
from app.plugins.watchlist import store as wl_store  # noqa: E402

OLD_WL_STOCK = {
    "kind", "code", "name", "added_at", "order", "group",
    "quote", "quote_source", "regime", "sector", "div", "flow", "badges",
}


class _Bar:
    def __init__(self, day: str, close: float) -> None:
        self.time = datetime.strptime(day, "%Y%m%d")
        self.close = close


class _GlobalAwareQuotes:
    """严格区分 A 股 normalize 与外盘 global_ex_quote 的假行情门面。"""

    SPECS: Dict[str, Dict[str, Any]] = {
        "^N225": {"code": "^N225", "market": 12, "ex_code": "NK0Y", "fallbacks": ("C_NQJP",), "name": "日经225", "decimals": 2},
        "^KS11": {"code": "^KS11", "market": 12, "ex_code": "D_NQKR", "fallbacks": (), "name": "韩国KOSPI", "decimals": 2},
        "NQ=F": {"code": "NQ=F", "market": 12, "ex_code": "A_NDX", "fallbacks": (), "name": "纳指期货", "decimals": 2},
        "^IXIC": {"code": "^IXIC", "market": 12, "ex_code": "A_IXIC", "fallbacks": (), "name": "纳斯达克", "decimals": 2},
        "^GSPC": {"code": "^GSPC", "market": 12, "ex_code": "A_SPX", "fallbacks": (), "name": "标普500", "decimals": 2},
        "^DJI": {"code": "^DJI", "market": 12, "ex_code": "A_DJI", "fallbacks": (), "name": "道琼斯", "decimals": 2},
        "HSI": {"code": "HSI", "market": 27, "ex_code": "HSI", "fallbacks": (), "name": "恒生指数", "decimals": 2},
    }

    def __init__(
        self,
        global_quotes: Optional[Dict[str, Dict[str, Any]]] = None,
        *,
        daily: Optional[Dict[str, List[_Bar]]] = None,
        ex_boom: bool = False,
    ) -> None:
        self._global_quotes = dict(global_quotes or {})
        self._daily = dict(daily or {})
        self._ex_boom = ex_boom
        self.normalize_calls: List[str] = []
        self.live_hub_calls: List[List[str]] = []
        self.global_quote_calls: List[List[str]] = []

    def resolve_global_index(self, code: str) -> Optional[Dict[str, Any]]:
        raw = str(code or "").strip().replace("%5E", "^").replace("%5e", "^").replace("%3D", "=").replace("%3d", "=")
        return self.SPECS.get(raw.upper())

    def normalize(self, code: str) -> Optional[str]:
        self.normalize_calls.append(str(code))
        if self.resolve_global_index(code) is not None:
            raise AssertionError(f"外盘代码绝不可混入 A 股 quotes.normalize: {code!r}")
        from app.core.quotes import normalize
        return normalize(code)

    def daily_bars(self, glb: str, count: int = 8, adjust: Optional[str] = None):
        return list(self._daily.get(glb, []))[-count:]

    def live_quotes_map(self, codes=None, **_kw):
        c_list = [str(c) for c in (codes or [])]
        self.live_hub_calls.append(c_list)
        for c in c_list:
            if self.resolve_global_index(c) is not None:
                raise AssertionError(f"外盘代码绝不可混入 A 股 live_quotes_map: {c!r}")
        return {}

    def global_ex_quote(self, codes: Sequence[str], **_kw) -> Dict[str, Dict[str, Any]]:
        req = [str(c) for c in codes]
        self.global_quote_calls.append(req)
        if self._ex_boom:
            raise RuntimeError("7727 通道临时不可用")
        return {c: dict(self._global_quotes[c]) for c in req if c in self._global_quotes}


class _MiniCtx:
    """最小假 ctx（仅写 tmp_path，不碰任何生产路径）。"""

    id = "watchlist"

    def __init__(self, tmp_path: Path, doc: Dict[str, Any], quotes: Any = None, replay: bool = False) -> None:
        tmp_path.mkdir(parents=True, exist_ok=True)
        self.wl_path = tmp_path / "watchlist.json"
        self.wl_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        self.quotes = quotes
        self._replay = replay
        self.sim = types.SimpleNamespace(
            is_replay=lambda: self._replay,
            cache_scope=lambda g="stream": "replay:test:20261210:14:30:00" if self._replay else "live",
            effective_now=lambda: datetime(2026, 12, 10, 14, 30, 0),
        )
        self.trade_clock = types.SimpleNamespace(
            is_trading_day=lambda d=None: True,
            postclose=lambda now=None: False,
            expected_data_date8=lambda now=None: "20261210",
        )

    def panel_json(self, name: str) -> Dict[str, Any]:
        if name == "watchlist":
            return json.loads(self.wl_path.read_text(encoding="utf-8"))
        raise FileNotFoundError(name)

    def panel_write(self, name: str, payload: Dict[str, Any]) -> Path:
        assert name == "watchlist"
        self.wl_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.wl_path

    def json_read(self, name: str) -> Any:
        if name == "stock_names":
            return {"names": {"603629": "利通电子"}, "etfs": {}}
        raise FileNotFoundError(name)

    def db_read(self, name: str):
        raise FileNotFoundError(name)


def _base_doc() -> Dict[str, Any]:
    return {
        "meta": {"schema_version": "1.0.0", "document_type": "watchlist", "source": "server"},
        "groups": [
            {"id": "stock_default", "name": "自选", "kind": "stock", "order": 0},
            {"id": "g_intl", "name": "海外观察", "kind": "stock", "order": 1},
            {"id": "sector_default", "name": "板块", "kind": "sector", "order": 100},
        ],
        "items": [
            {
                "kind": "stock", "code": "603629.SH", "name": "利通电子",
                "added_at": "2026-12-10 09:30:00", "order": 0, "group": "stock_default",
            },
        ],
    }


def _client(ctx: _MiniCtx) -> TestClient:
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/watchlist")
    return TestClient(app)


def test_to_ts_code_and_name_lookup_global_fallback_without_ctx() -> None:
    """无 ctx 时兜底匹配全部 17 个已知外盘代码并补全标准中文名，非法代码仍返回 None。"""
    expected = {
        "^N225": ("^N225", "日经225"),
        "^KS11": ("^KS11", "韩国KOSPI"),
        "NQ=F": ("NQ=F", "纳指期货"),
        "^IXIC": ("^IXIC", "纳斯达克"),
        "^GSPC": ("^GSPC", "标普500"),
        "^DJI": ("^DJI", "道琼斯"),
        "^HSI": ("^HSI", "恒生指数"),
        "A_DJI": ("A_DJI", "道琼斯"),
        "A_SPX": ("A_SPX", "标普500"),
        "A_IXIC": ("A_IXIC", "纳斯达克"),
        "A_NDX": ("A_NDX", "纳斯达克100"),
        "NK0Y": ("NK0Y", "日经225期指"),
        "C_NQJP": ("C_NQJP", "纳斯达克日本"),
        "D_NQKR": ("D_NQKR", "纳斯达克韩国"),
        "A_SOX": ("A_SOX", "费城半导体"),
        "A_HXC": ("A_HXC", "金龙中国指数"),
        "CNY0": ("CNY0", "富时A50期指"),
        "HSI": ("HSI", "恒生指数"),
    }
    for raw, (canon, cname) in expected.items():
        assert wl_store._to_ts_code(raw) == canon
        assert wl_store._to_ts_code(raw.lower()) == canon
        assert wl_store._name_or_lookup(None, canon, "") == cname
        assert wl_store._name_or_lookup(None, canon, "????") == cname
        assert wl_store._name_or_lookup(None, canon, canon) == cname

    assert wl_store._to_ts_code("%5EN225") == "^N225"
    assert wl_store._to_ts_code("NQ%3DF") == "NQ=F"
    assert wl_store._to_ts_code("abc") is None
    assert wl_store._to_ts_code("^NOPE") is None
    assert wl_store._to_ts_code("700000") is None


def test_global_indices_add_state_quotes_move_remove_full_loop(tmp_path: Path) -> None:
    """^N225 / ^IXIC / NQ=F 全闭环：add -> state(watched=True) -> quotes(实盘&EOD) -> move -> remove。"""
    backend._reset_cache()
    backend._reset_disk_state()
    quotes = _GlobalAwareQuotes(
        {
            "^N225": {
                "code": "^N225", "ex_code": "NK0Y", "name": "日经225",
                "price": 39250.5, "prev_close": 38900.0, "change_pct": 0.901,
                "asof": "2026-12-11", "source": "eltdx:ex",
            },
            "^IXIC": {
                "code": "^IXIC", "ex_code": "A_IXIC", "name": "纳斯达克",
                "price": 19842.15, "prev_close": 19600.0, "change_pct": 1.2355,
                "asof": "2026-12-11", "source": "eltdx:ex",
            },
            "NQ=F": {
                "code": "NQ=F", "ex_code": "A_NDX", "name": "纳指期货",
                "price": 21500.25, "prev_close": 21265.0, "change_pct": 1.1063,
                "asof": "2026-12-11", "source": "eltdx:ex",
            },
        },
        daily={"sh603629": [_Bar("20261210", 80.0), _Bar("20261211", 84.0)]},
    )
    ctx = _MiniCtx(tmp_path, _base_doc(), quotes=quotes)
    client = _client(ctx)

    # 1. add（空名自动补标准中文名，显式名保留）
    r_n225 = client.post("/api/p/watchlist/add", json={"code": "^N225", "kind": "stock"})
    assert r_n225.status_code == 200 and r_n225.json()["action"] == "added" and r_n225.json()["code"] == "^N225"

    r_ixic = client.post("/api/p/watchlist/add", json={"code": "^ixic", "name": "", "kind": "stock"})
    assert r_ixic.status_code == 200 and r_ixic.json()["code"] == "^IXIC"

    r_nq = client.post("/api/p/watchlist/add", json={"code": "NQ=F", "name": "纳指期货", "kind": "stock"})
    assert r_nq.status_code == 200 and r_nq.json()["code"] == "NQ=F"

    # 非法外盘仍报 422
    assert client.post("/api/p/watchlist/add", json={"code": "^INVALID", "kind": "stock"}).status_code == 422

    # 2. state(watched=True)（含 URL 编码与大小写）
    for code_q, canon in (("%5EN225", "^N225"), ("^IXIC", "^IXIC"), ("NQ%3DF", "NQ=F")):
        st = client.get(f"/api/p/watchlist/state?kind=stock&code={code_q}").json()
        assert st["ok"] is True and st["code"] == canon and st["watched"] is True

    # 3. quotes：默认 EOD 与 live 模式均批量调 global_ex_quote 且绝不触碰 A 股 normalize / live_quotes_map
    for mode in ("", "live"):
        backend._reset_cache()
        quotes.global_quote_calls.clear()
        quotes.normalize_calls.clear()
        url = "/api/p/watchlist/enriched" + (f"?mode={mode}" if mode else "")
        body = client.get(url).json()
        by_code = {x["code"]: x for x in body["items"] if x["kind"] == "stock"}

        assert set(by_code["^N225"]) == OLD_WL_STOCK
        assert by_code["^N225"]["name"] == "日经225"
        assert by_code["^N225"]["quote"]["price"] == 39250.5
        assert by_code["^N225"]["quote"]["change_pct"] == 0.901
        assert by_code["^N225"]["quote"]["asof"] == "2026-12-11"
        assert by_code["^N225"]["quote"]["source"] == "eltdx:ex"

        assert by_code["^IXIC"]["name"] == "纳斯达克"
        assert by_code["^IXIC"]["quote"]["price"] == 19842.15
        assert by_code["^IXIC"]["quote"]["change_pct"] == 1.2355

        assert by_code["NQ=F"]["name"] == "纳指期货"
        assert by_code["NQ=F"]["quote"]["price"] == 21500.25
        assert by_code["NQ=F"]["quote"]["change_pct"] == 1.1063

        # A 股同步正常
        assert by_code["603629.SH"]["quote"]["price"] == 84.0
        assert len(quotes.global_quote_calls) == 1
        assert set(quotes.global_quote_calls[0]) == {"^N225", "^IXIC", "NQ=F"}
        assert all(c == "603629.SH" for c in quotes.normalize_calls)

    # /items?quotes=1 同样拼接外盘报价
    items_q = client.get("/api/p/watchlist/items?quotes=1").json()
    by_item = {x["code"]: x for x in items_q["items"]}
    assert by_item["^N225"]["quote"]["price"] == 39250.5
    assert by_item["^IXIC"]["quote"]["change_pct"] == 1.2355
    assert by_item["NQ=F"]["quote"]["source"] == "eltdx:ex"

    # 4. move 到自定义分组
    mv = client.post("/api/p/watchlist/move", json={"code": "^N225", "group": "g_intl"}).json()
    assert mv == {"ok": True, "code": "^N225", "from": "stock_default", "group": "g_intl"}

    # 5. remove 全部 3 只外盘 -> state(watched=False)
    for code in ("^N225", "^IXIC", "NQ=F"):
        rm = client.post("/api/p/watchlist/remove", json={"code": code}).json()
        assert rm["ok"] is True and rm["removed"] == 1
        st = client.get("/api/p/watchlist/state", params={"kind": "stock", "code": code}).json()
        assert st["watched"] is False


def test_global_quotes_sealed_in_sim_replay_and_tolerant_to_ex_errors(tmp_path: Path) -> None:
    """回放态绝不调用 global_ex_quote 且外盘 quote 安全留空；实盘 7727 异常时优雅降级不报错。"""
    backend._reset_cache()
    backend._reset_disk_state()
    doc = _base_doc()
    doc["items"].append({
        "kind": "stock", "code": "^N225", "name": "日经225",
        "added_at": "2026-12-10 09:30:00", "order": 1, "group": "stock_default",
    })

    # 1) 回放态封存
    replay_quotes = _GlobalAwareQuotes(
        {"^N225": {"code": "^N225", "price": 99999.0, "change_pct": 9.9, "asof": "2026-12-13", "source": "eltdx:ex"}},
        daily={"sh603629": [_Bar("20261209", 80.0), _Bar("20261210", 82.0)]},
    )
    rctx = _MiniCtx(tmp_path / "replay", doc, quotes=replay_quotes, replay=True)
    rclient = _client(rctx)

    body = rclient.get("/api/p/watchlist/enriched?mode=live").json()
    n225 = next(x for x in body["items"] if x["code"] == "^N225")
    assert n225["quote"] is None, "回放态外盘报价必须安全留空防未来泄露"
    assert replay_quotes.global_quote_calls == [], "回放态不得调用 global_ex_quote"

    items_q = rclient.get("/api/p/watchlist/items?quotes=1").json()
    n225_item = next(x for x in items_q["items"] if x["code"] == "^N225")
    assert n225_item["quote"] is None
    assert replay_quotes.global_quote_calls == []

    # 2) 非回放态 7727 通道异常 -> 优雅降级返回 200，不影响 A 股
    backend._reset_cache()
    boom_quotes = _GlobalAwareQuotes(
        daily={"sh603629": [_Bar("20261209", 80.0), _Bar("20261210", 84.0)]},
        ex_boom=True,
    )
    lctx = _MiniCtx(tmp_path / "live", doc, quotes=boom_quotes, replay=False)
    body2 = _client(lctx).get("/api/p/watchlist/enriched").json()
    by_code = {x["code"]: x for x in body2["items"] if x["kind"] == "stock"}
    assert by_code["^N225"]["quote"] is None
    assert by_code["603629.SH"]["quote"]["price"] == 84.0
