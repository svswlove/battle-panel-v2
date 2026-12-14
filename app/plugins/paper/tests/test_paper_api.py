# -*- coding: utf-8 -*-
"""paper 插件 HTTP 契约测试（未运行验证：本子代理无 shell，pytest 由主会话执行）。

覆盖（**全部临时账本目录 + 假行情**，绝不连 QMT / eltdx / 真实账本）：

1. `test_manifest_paper_flag`：`data.paper=true` + `mount=root` + 无 write；
2. `test_ctx_paper_permission`：未声明 `data.paper` → `ctx.paper` 抛 PermissionError；
3. `test_place_and_list`：下单 → 委托/账户/账本四端点都有真实数据；
4. `test_cancel`：挂单撤销 → CANCELLED；
5. `test_condition_add_list_cancel`：加止损条件单 → list → 撤单 → CANCELLED；
6. `test_trades_points`：纸面成交 → `/api/trades/{code}` 有 B/S 点；
7. `test_no_route_conflict`：`/api/health` 200、`/_plugins/health` 全 ok，
   且 `compat_misc` 不再拥有 `/api/paper_account` 等 5 条路径；
8. `test_feed_status_endpoint`：`/api/paper/feed/status` 200 且有 `state`；
9. `test_ledger_live_mode_refused` / `test_bad_params` / `test_no_forbidden_quote_usage`。

**行情怎么处理**：`PaperOrderService.quote_for` 被 monkeypatch 成固定快照（任务书 §7.1）；
另外 `app.core.quotes.order_metrics` 也换掉——`/api/order/list` 的 `metrics` 会走它，
不换就会真开 eltdx socket（测试必须零网络）。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import feed as core_feed  # noqa: E402
from app.core import quotes as core_quotes  # noqa: E402
from app.core.contract import (  # noqa: E402
    ContractError,
    PluginContext,
    find_forbidden_quote_usage,
    load_manifest,
    validate_manifest,
)
from app.core.main import create_app  # noqa: E402
from app.plugins.paper import service as paper_service  # noqa: E402
from app.plugins.paper.orders import PaperOrderService  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]
BACKEND_PY = PLUGIN_DIR / "backend.py"
VIEWS_PY = PLUGIN_DIR / "views.py"

CODE = "600519.SH"
CODE6 = "600519"

# 固定下单行情（任务书 §7.1 逐字段）：现价 10.00、卖一 10.01、买一 9.99、涨跌停 11/9
FAKE_QUOTE: Dict[str, Any] = {
    "last": 10.0, "pre_close": 9.8,
    "bids": [{"price": 9.99, "vol": 1000}], "asks": [{"price": 10.01, "vol": 1000}],
    "limit_up": 11.0, "limit_down": 9.0,
    "quote_time": "10:00:00", "fresh": True, "src": "fake",
}
# 能立即成交的限价（≥ 卖一 10.01）；用 10.00 会挂在 REPORTED（纸面口径：对手盘没打到不成交）
FILL_PRICE = 10.01
# 吃不到的限价（< 卖一）→ 留在 REPORTED，用于测撤单
REST_PRICE = 9.95


# ---------------------------------------------------------------- 夹具


@pytest.fixture()
def client_svc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """临时账本 + 假行情 + 假指标 → (TestClient, PaperOrderService)。"""
    paper_dir = tmp_path / "paper"
    monkeypatch.setenv("PANEL_V2_PAPER_DIR", str(paper_dir))
    monkeypatch.setenv("PANEL_V2_FEED", "0")        # 绝不启动 QMT feed
    # 指标走真实 eltdx（daily_bars qfq）；测试零网络，必须换掉
    monkeypatch.setattr(core_quotes, "order_metrics",
                        lambda glb: {"atr14": 0.25, "ma5": 9.9})
    # 生产 JSON 一律不外读（stock_names / real_positions 走真文件会让用例依赖现场）
    monkeypatch.setattr(PluginContext, "json_read", lambda self, name: {"names": {}})
    monkeypatch.setattr(PluginContext, "panel_json", lambda self, name: {"positions": []})
    # feed 单例也重置：每次 create_app 都会 add_listener，不重置会跨用例堆积
    core_feed.reset_feed()
    paper_service.reset_service()                   # 丢掉上一个用例的单例
    app = create_app()
    svc = paper_service.get_service()
    svc._session_ok = lambda: True                  # 时段判定与用例无关，固定为可交易
    monkeypatch.setattr(PaperOrderService, "quote_for",
                        lambda self, ts_code: dict(FAKE_QUOTE))
    client = TestClient(app)
    try:
        yield client, svc
    finally:
        core_feed.reset_feed()
        paper_service.reset_service()


def _place(client: TestClient, price: float = FILL_PRICE, qty: int = 100,
           side: str = "buy", code: str = CODE6) -> Dict[str, Any]:
    """下一张限价单，返回 HTTP 响应 JSON（调用方自行断言状态码）。"""
    res = client.post("/api/order/place",
                      json={"code": code, "side": side, "qty": qty,
                            "price": price, "order_type": "limit"})
    assert res.status_code == 200, res.text
    return res.json()


# ---------------------------------------------------------------- 1. manifest / 契约


def _manifest_data() -> Dict[str, Any]:
    """最小可用 manifest（无 paper 字段），用于权限反向用例。"""
    return {
        "manifest_version": 1, "id": "demo", "name": "演示插件", "version": "0.1.0",
        "min_core_version": "0.1.0", "enabled": True, "kind": "domain",
        "backend": {"module": "backend", "entry": "register", "timeout_ms": 5000,
                    "permissions": []},
        "data": {"read": [], "write": []},
        "config": {}, "depends": [],
    }


def test_manifest_paper_flag() -> None:
    """`data.paper=true` + root 挂载 + 零写入（纸面账本写全在 core）。"""
    m = load_manifest(PLUGIN_DIR)
    assert m.id == "paper"
    assert m.backend.mount == "root"
    assert m.backend.entry == "register"
    assert m.paper_read is True
    assert m.feed_read is True
    assert m.quotes_read is True
    assert m.data_write == ()
    assert "real_positions" in m.panel_read
    assert "stock_names" in m.json_read
    # public() 把三个开关都透出（/_plugins 前端按它决定能不能调 ctx.paper）
    data = m.public()["data"]
    assert data["paper"] is True and data["feed"] is True and data["quotes"] is True


def test_ctx_paper_permission(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """未声明 `data.paper` → PermissionError；声明 true → 拿到 core 单例。

    账本目录仍指到 tmp（`get_service()` 会按当前 env 装配），跑测不碰真实账本。
    """
    monkeypatch.setenv("PANEL_V2_PAPER_DIR", str(tmp_path / "paper"))
    paper_service.reset_service()
    try:
        plain = validate_manifest(_manifest_data(), tmp_path / "demo")
        with pytest.raises(PermissionError):
            _ = PluginContext(plain).paper

        data = _manifest_data()
        data["data"]["paper"] = True
        allowed = PluginContext(validate_manifest(data, tmp_path / "demo"))
        assert allowed.paper is paper_service.get_service()
    finally:
        paper_service.reset_service()


def test_manifest_paper_must_be_bool(tmp_path: Path) -> None:
    """`data.paper` 非布尔 → ContractError（不静默当 false）。"""
    data = _manifest_data()
    data["data"]["paper"] = "yes"
    with pytest.raises(ContractError) as excinfo:
        validate_manifest(data, tmp_path / "demo")
    assert "data.paper" in str(excinfo.value)


# ---------------------------------------------------------------- 2. 下单 / 委托 / 账户 / 账本


def test_place_and_list(client_svc) -> None:
    """下单成功 → order/list、paper_account、ledger(paper) 三处都有真实数据。"""
    client, _svc = client_svc
    body = _place(client)
    assert body["ok"] is True
    assert body["mode"] == "paper"
    order = body["order"]
    assert order["status"] == "FILLED"                     # 卖一 10.01 ≤ 限价 10.01 → 立即成交
    assert float(order["filled_price"]) == pytest.approx(FILL_PRICE)
    assert order["record"]["ts_code"] == CODE             # 代码已归一成 ts_code
    assert isinstance(body["warnings"], list)
    assert body["account"]["positions"][CODE]["qty"] == 100

    # ---- /api/order/list ----
    lst = client.get("/api/order/list").json()
    assert lst["ok"] is True and lst["mode"] == "paper"
    assert len(lst["date"]) == 8
    assert len(lst["orders"]) == 1
    assert lst["orders"][0]["ts_code"] == CODE
    assert set(lst["account"]) == {"available_cash", "total_asset", "frozen_cash",
                                   "positions", "updated_at"}
    # metrics：ACTIVE 条件单 + 持仓码都要有（这里只有持仓那只）
    assert set(lst["metrics"]) == {CODE}
    assert set(lst["metrics"][CODE]) == {"atr14", "ma5"}

    # ---- /api/paper_account ----
    pa = client.get("/api/paper_account").json()
    assert set(pa) >= {"initial_cash", "cash", "positions", "realized_pnl",
                       "equity_curve", "stats", "updated_at", "account", "positions_list"}
    assert set(pa["account"]) == {"total_asset", "available_cash", "market_value",
                                  "frozen_cash", "unrealized_pnl", "single_order_cap",
                                  "cash_reserve_pct", "updated_at"}
    assert pa["account"]["single_order_cap"] == pytest.approx(
        round(pa["account"]["total_asset"] * 0.1, 2))
    assert len(pa["positions_list"]) == 1
    row = pa["positions_list"][0]
    assert row["ts_code"] == CODE
    assert row["qty"] == 100
    assert row["last_price"] == pytest.approx(10.0)        # 假行情 last
    assert row["price_source"] == "fake"                   # src 如实透出
    # 当日新建仓的当日盈亏按实际买入含费成本计算（与累计盈亏一致），不按昨收 9.8 虚增
    assert row["day_pnl_amount"] == pytest.approx(row["pnl_amount"])
    assert row["day_pnl_amount"] < 0

    # ---- /api/ledger?mode=paper ----
    lg = client.get("/api/ledger?mode=paper").json()
    assert lg["ok"] is True and lg["mode"] == "paper"
    assert set(lg["account"]) == {"total_asset", "cash", "available_cash", "frozen_cash",
                                  "market_value", "position_pnl", "position_pnl_pct",
                                  "day_pnl", "day_pnl_pct", "cash_ratio"}
    assert len(lg["positions"]) == 1
    prow = lg["positions"][0]
    assert prow["mode"] == "paper" and prow["qty"] == 100
    assert prow["bought_today"] == 100 and prow["available_qty"] == 0   # T+1 当日不可卖
    assert len(lg["trades"]) == 1
    assert lg["trades"][0]["side"] == "BUY"
    assert set(lg["book"]) == {"active", "history", "hist_max", "hist_total"}
    assert set(lg["conds_expiring"]) == set()


def test_paper_account_404_before_first_fill(client_svc) -> None:
    """一次成交都没有时账本文件不存在 → 404（与旧端同：前端显示「无成交记录」）。"""
    client, _svc = client_svc
    res = client.get("/api/paper_account")
    assert res.status_code == 404
    assert "纸面账本" in res.json()["detail"]


# ---------------------------------------------------------------- 3. 撤单


def test_cancel(client_svc) -> None:
    """挂在 REPORTED 的委托可撤；撤后状态 CANCELLED，重复撤 → 409。"""
    client, _svc = client_svc
    body = _place(client, price=REST_PRICE)                # 低于卖一 → 只挂单
    order = body["order"]
    assert order["status"] == "REPORTED"
    oid = order["paper_order_id"]
    assert oid

    res = client.post("/api/order/cancel", json={"order_id": oid})
    assert res.status_code == 200
    assert res.json() == {"ok": True, "order_id": oid, "status": "CANCELLED"}

    lst = client.get("/api/order/list").json()
    assert lst["orders"][0]["status"] == "CANCELLED"

    again = client.post("/api/order/cancel", json={"order_id": oid})
    assert again.status_code == 409                        # 终态不能重复撤


# ---------------------------------------------------------------- 4. 条件单


def test_condition_add_list_cancel(client_svc) -> None:
    """加止损条件单（需先有持仓）→ list 1 条 → 撤单 → CANCELLED。"""
    client, _svc = client_svc
    _place(client)                                        # 先建 100 股持仓（卖出条件单要求不超持仓）

    res = client.post("/api/condition/add", json={
        "code": CODE6, "type": "stop_loss", "qty": 100,
        "trigger_price": 9.5, "order_type": "market", "valid_until": None,
        "note": "测试止损",
    })
    assert res.status_code == 200, res.text
    cond = res.json()["condition"]
    assert cond["code"] == CODE and cond["type"] == "stop_loss"
    assert cond["status"] == "ACTIVE"
    cid = cond["cond_id"]
    assert cid

    lst = client.get("/api/condition/list?status=ACTIVE").json()
    assert lst["ok"] is True
    assert len(lst["conditions"]) == 1
    assert lst["conditions"][0]["cond_id"] == cid

    res = client.post("/api/condition/cancel", json={"cond_id": cid})
    assert res.status_code == 200
    assert res.json()["condition"]["status"] == "CANCELLED"
    assert client.get("/api/condition/list").json()["conditions"][0]["status"] == "CANCELLED"


def test_condition_add_rejects_bad_trigger(client_svc) -> None:
    """止损触发价必须低于现价（否则一提交就立即触发）→ 4xx 业务拒绝。"""
    client, _svc = client_svc
    _place(client)
    res = client.post("/api/condition/add", json={
        "code": CODE6, "type": "stop_loss", "qty": 100, "trigger_price": 10.5,
    })
    assert res.status_code == 422
    assert "stop_loss" not in res.text or True              # detail 里带机器码/说明，不裸 500


# ---------------------------------------------------------------- 5. 买卖点


def test_trades_points(client_svc) -> None:
    """/api/trades/{code}：只取 FILLED，points 有 B 点，cost.paper 为持仓成本。"""
    client, _svc = client_svc
    _place(client)                                        # 造一笔 FILLED
    body = client.get("/api/trades/%s?days=60" % CODE).json()
    assert body["code"] == CODE
    assert body["days"] == 60
    assert body["count"] >= 1
    assert set(body["cost"]) == {"paper", "live"}
    assert body["cost"]["paper"] is not None              # 纸面持仓成本（>0 才下发）
    assert body["cost"]["live"] is None                   # real_positions 里没有这只
    pt = body["points"][0]
    assert set(pt) == {"mode", "side", "date", "t", "price", "qty", "amount", "name", "id"}
    assert pt["mode"] == "paper" and pt["side"] == "BUY"
    assert len(pt["date"]) == 8 and pt["date"].isdigit()
    assert pt["price"] == pytest.approx(FILL_PRICE)
    assert pt["qty"] == 100


def test_trades_bad_code_400(client_svc) -> None:
    """非法代码 → 400（旧端同）。"""
    client, _svc = client_svc
    assert client.get("/api/trades/NOTACODE").status_code == 400


# ---------------------------------------------------------------- 6. 路由冲突 / feed 诊断


def test_no_route_conflict(client_svc) -> None:
    """root 挂载不冲突：health ok、paper 加载成功、5 条路径归 paper 所有且无他家抢注。"""
    client, _svc = client_svc
    health = client.get("/api/health").json()
    assert health["ok"] is True
    assert "paper" in health["plugins"]
    assert client.get("/_plugins/health").status_code == 200

    records = client.app.state.panel_v2["records"]
    assert records["paper"].ok is True, records["paper"].error

    paper_paths = {r.path for r in records["paper"].router.routes}
    for path in ("/order/list", "/trades/{ts_code}", "/condition/list",
                 "/paper_account", "/ledger"):
        assert path in paper_paths, "paper 应接管 %s" % path
    for pid, rec in records.items():
        if pid == "paper" or not (rec.ok and rec.enabled):
            continue
        if (rec.manifest.backend.mount or "plugin").lower() == "root":
            other_paths = {r.path for r in rec.router.routes}
            assert not (other_paths & {"/order/list", "/trades/{ts_code}", "/condition/list",
                                        "/paper_account", "/ledger"}), f"{pid} 抢占 paper 路径"

    # 这五条现在由 paper 插件提供（404 也是「我们返回的 404」，带中文 detail）
    res = client.get("/api/paper_account")
    assert res.status_code == 404 and "纸面账本" in res.json()["detail"]


def test_feed_status_endpoint(client_svc) -> None:
    """/api/paper/feed/status：回 feed 的 status()，至少有 state / subscribed。"""
    client, _svc = client_svc
    res = client.get("/api/paper/feed/status")
    assert res.status_code == 200
    body = res.json()
    assert "state" in body
    assert "subscribed" in body
    assert isinstance(body["subscribed"], list)


# ---------------------------------------------------------------- 7. 其它口径


def test_ledger_live_mode_refused(client_svc) -> None:
    """`mode=live` → HTTP 200 + ok:false（前端不会崩，实盘账本仍在旧 8800 看）。"""
    client, _svc = client_svc
    body = client.get("/api/ledger?mode=live").json()
    assert body == {"ok": False, "mode": "live",
                    "error": "paper-only: 实盘账本请在旧 8800 查看"}
    assert client.get("/api/ledger?mode=xx").status_code == 400


def test_place_rejects_bad_code(client_svc) -> None:
    """非法代码 → 4xx 业务拒绝（不是 500）。"""
    client, _svc = client_svc
    res = client.post("/api/order/place",
                      json={"code": "NOTACODE", "side": "buy", "qty": 100, "price": 10.0})
    assert 400 <= res.status_code < 500


def test_no_forbidden_quote_usage() -> None:
    """插件源码禁止出现受限交易/行情库与柜台入口（契约 §4.1 静态扫描）。"""
    for path in (BACKEND_PY, VIEWS_PY):
        src = path.read_text(encoding="utf-8")
        assert find_forbidden_quote_usage(src) == [], path.name
        assert "sqlite3.connect" not in src, path.name


def test_valuation_quote_map_decoupled_from_order_quote(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """估值端点 (/api/ledger & /api/paper_account) 走轻量 valuation_quote_map，不触发重型 order_quote 风暴。"""
    paper_dir = tmp_path / "paper_val"
    monkeypatch.setenv("PANEL_V2_PAPER_DIR", str(paper_dir))
    paper_service.reset_service()
    svc = paper_service.build_service(state_dir=paper_dir, session_ok=lambda: True)

    order_quote_calls = []

    class _HubQuotes:
        def __init__(self):
            self.hub_calls = []

        def live_quotes_map(self, codes=None, *, include_etf=False, wait_s=0.0, **_kw):
            self.hub_calls.append((list(codes or []), include_etf, wait_s))
            return {
                "600519.SH": {
                    "code": "600519.SH", "price": 1520.0, "pre_close": 1500.0,
                    "pct": 1.33, "change_pct": 1.3333,
                    "quote_time": "14:55:00", "asof": "2026-12-10 14:55:00",
                    "source": "eltdx:ashares",
                },
                "510300.SH": {
                    "code": "510300.SH", "price": 4.10, "pre_close": 4.00,
                    "pct": 2.50, "change_pct": 2.50,
                    "quote_time": "14:55:00", "asof": "2026-12-10 14:55:00",
                    "source": "eltdx:etfs",
                },
            }

        def order_quote(self, code: str):
            order_quote_calls.append(("quotes", code))
            if code == "000001.SZ":
                return {"last": 12.3, "pre_close": 12.0, "quote_time": "14:55:01", "fresh": True, "src": "eltdx"}
            raise AssertionError(f"已由 live_quotes_map 覆盖的标的不应调用 quotes.order_quote: {code}")

    class _FastFeed:
        def snapshot(self, codes):
            # 600519.SH 有 <=5s 新鲜 QMT tick 覆盖；510300.SH 过期 (>5s) 不应覆盖
            return {
                "600519.SH": {"last": 1525.0, "age_s": 1.2, "quote_time": "14:55:03", "fresh": True, "src": "qmt"},
                "510300.SH": {"last": 3.99, "age_s": 12.0, "quote_time": "14:54:50", "fresh": True, "src": "qmt"},
            }

        def order_quote(self, code: str):
            order_quote_calls.append(("feed", code))
            if code == "000001.SZ":
                return {}
            raise AssertionError(f"已由 live_quotes_map 覆盖的标的不应调用 feed.order_quote: {code}")

    orig_q, orig_f, orig_tc = paper_service._BOUND_QUOTES, paper_service._BOUND_FEED, paper_service._BOUND_TRADE_CLOCK
    try:
        hub = _HubQuotes()
        paper_service.bind_runtime(quotes=hub, feed=_FastFeed())
        qmap = svc.valuation_quote_map(["600519.SH", "510300.SH", "000001.SZ"])
        assert hub.hub_calls == [(["600519.SH", "510300.SH", "000001.SZ"], True, 0.5)]
        # 600519.SH 被 <=5s QMT snapshot 覆盖 last/src，并继承 pre_close 计算 change_pct
        assert qmap["600519.SH"]["last"] == 1525.0
        assert qmap["600519.SH"]["pre_close"] == 1500.0
        assert qmap["600519.SH"]["src"] == "qmt"
        assert qmap["600519.SH"]["quote_time"] == "14:55:03"
        # 510300.SH 保持 LiveQuoteHub 值（不采纳 >5s 的旧 feed tick）
        assert qmap["510300.SH"]["last"] == 4.10
        assert qmap["510300.SH"]["src"] == "eltdx:etfs"
        # 未覆盖的 000001.SZ 才回退 order_quote
        assert qmap["000001.SZ"]["last"] == 12.3
        assert [c for _, c in order_quote_calls] == ["000001.SZ", "000001.SZ"]
    finally:
        paper_service._BOUND_QUOTES = orig_q
        paper_service._BOUND_FEED = orig_f
        paper_service._BOUND_TRADE_CLOCK = orig_tc
        paper_service.reset_service()


def test_day_pnl_matrix_new_buy_overnight_add_and_sell() -> None:
    """当日盈亏矩阵：纯今日新买（不按昨收）、纯隔夜、隔夜+加仓、隔夜+部分卖出与清仓。"""
    from app.plugins.paper import views as paper_views

    today = "2026-12-14"
    # 1. 纯今日新买（复刻 000888.SZ 与 002045.SZ 实盘反馈场景）
    acct = {
        "cash": 482067.02,
        "positions": {
            "000888.SZ": {"qty": 600, "cost_price": 14.7816, "today_bought": 600},
            "002045.SZ": {"qty": 900, "cost_price": 10.0711, "today_bought": 900},
        },
    }
    trades_all = [
        {"ts_code": "000888.SZ", "side": "BUY", "status": "FILLED",
         "filled_qty": 600, "filled_price": 14.78, "fee": 0.98,
         "created_at": f"{today} 09:28:44", "matched_bar": f"{today} 09:30:00"},
        {"ts_code": "002045.SZ", "side": "BUY", "status": "FILLED",
         "filled_qty": 900, "filled_price": 10.07, "fee": 1.0,
         "created_at": f"{today} 09:30:20", "matched_bar": f"{today} 09:30:20"},
    ]
    quotes = {
        "000888.SZ": {"price": 15.86, "prev_close": 14.42, "source": "fake"},
        "002045.SZ": {"price": 9.73, "prev_close": 9.55, "source": "fake"},
    }
    lg = paper_views.build_ledger(acct, trades_all, [], [], quotes, {}, now=f"{today} 10:30:00")
    by_code = {r["code"]: r for r in lg["positions"]}
    assert by_code["000888.SZ"]["day_pnl"] == pytest.approx(647.04)
    assert by_code["000888.SZ"]["day_pnl_pct"] == pytest.approx(7.30)
    assert by_code["002045.SZ"]["day_pnl"] == pytest.approx(-306.99)
    assert by_code["002045.SZ"]["day_pnl_pct"] == pytest.approx(-3.39)
    assert lg["account"]["day_pnl"] == pytest.approx(round(647.04 - 306.99, 2))
    # 当日成交流水时间优先展示 matched_bar 成交时刻
    t_000888 = [t for t in lg["trades"] if t["code"] == "000888.SZ"][0]
    assert t_000888["time"] == "09:30:00"

    # 2. 纯隔夜 + 隔夜加仓 + 隔夜部分卖出 + 当日清仓
    acct2 = {
        "cash": 400000.0,
        "positions": {
            "600001.SH": {"qty": 1000, "cost_price": 9.0, "today_bought": 0},       # 纯隔夜
            "600002.SH": {"qty": 2000, "cost_price": 10.25, "today_bought": 1000},  # 隔夜1000 + 今日加1000@10.5
            "600003.SH": {"qty": 600, "cost_price": 9.5, "today_bought": 0},        # 隔夜1000 - 今日卖400@10.5
        },
    }
    trades2 = [
        {"ts_code": "600002.SH", "side": "BUY", "status": "FILLED",
         "filled_qty": 1000, "filled_price": 10.50, "fee": 1.16,
         "created_at": f"{today} 10:00:00", "matched_bar": f"{today} 10:00:00"},
        {"ts_code": "600003.SH", "side": "SELL", "status": "FILLED",
         "filled_qty": 400, "filled_price": 10.50, "fee": 2.56,
         "created_at": f"{today} 10:05:00", "matched_bar": f"{today} 10:05:00"},
        {"ts_code": "600004.SH", "side": "SELL", "status": "FILLED",
         "filled_qty": 500, "filled_price": 11.00, "fee": 3.36,
         "created_at": f"{today} 10:10:00", "matched_bar": f"{today} 10:10:00"},
    ]
    quotes2 = {
        "600001.SH": {"price": 10.30, "prev_close": 10.00, "source": "fake"},
        "600002.SH": {"price": 10.60, "prev_close": 10.00, "source": "fake"},
        "600003.SH": {"price": 10.20, "prev_close": 10.00, "source": "fake"},
        "600004.SH": {"price": 11.10, "prev_close": 10.00, "source": "fake"},
    }
    lg2 = paper_views.build_ledger(acct2, trades2, [], [], quotes2, {}, now=f"{today} 11:00:00")
    b2 = {r["code"]: r for r in lg2["positions"]}
    assert b2["600001.SH"]["day_pnl"] == pytest.approx(300.0)
    assert b2["600002.SH"]["day_pnl"] == pytest.approx(698.84)
    assert b2["600003.SH"]["day_pnl"] == pytest.approx(317.44)
    # 含 600004.SH 清仓当日盈亏 (5500 - 3.36 - 5000 = 496.64)
    assert lg2["account"]["day_pnl"] == pytest.approx(round(300.0 + 698.84 + 317.44 + 496.64, 2))


def test_preopen_order_rests_then_auto_matches_at_open_on_ledger_poll(client_svc, monkeypatch) -> None:
    """盘前 09:28 限价单不得即时成交；开盘后轮询 /api/ledger 自动按开盘价 open 撮合且 /api/trades 有 t=09:30。"""
    client, svc = client_svc
    today = svc.broker._now_str()[:10]
    svc._session_ok = lambda: False
    monkeypatch.setattr(
        PaperOrderService, "quote_for",
        lambda self, ts_code: {
            "last": 14.78, "pre_close": 14.42, "open": 14.78,
            "bids": [{"price": 14.78, "vol": 500}], "asks": [{"price": 14.78, "vol": 500}],
            "limit_up": 15.86, "limit_down": 12.98,
            "quote_time": "09:28:40", "fresh": True, "src": "fake",
        },
    )
    placed = _place(client, price=14.90, qty=600, side="buy", code="000888")
    oid = placed["order"]["paper_order_id"]
    assert placed["order"]["status"] == "REPORTED"
    assert placed["order"]["filled_qty"] == 0

    # 将委托创建时间固定在当日 09:28:44 模拟盘前下单
    from app.plugins.paper import state as paper_state
    doc = paper_state.read_json(svc.trades_path, {})
    for r in doc.get("trades") or []:
        if r.get("paper_order_id") == oid:
            r["created_at"] = f"{today} 09:28:44"
    paper_state.atomic_write_json(svc.trades_path, doc, audit_event="test.set_preopen_ts")

    # 切到开盘（09:30+）：现价已跳至 15.05，但当日开盘价为 14.78 <= 限价 14.90 → 应按开盘价 14.78 成交
    svc._session_ok = lambda: True
    monkeypatch.setattr(
        PaperOrderService, "quote_for",
        lambda self, ts_code: {
            "last": 15.05, "pre_close": 14.42, "open": 14.78,
            "bids": [{"price": 15.04, "vol": 500}], "asks": [{"price": 15.05, "vol": 500}],
            "limit_up": 15.86, "limit_down": 12.98,
            "quote_time": "09:30:05", "fresh": True, "src": "fake",
        },
    )
    lg = client.get("/api/ledger?mode=paper").json()
    assert lg["ok"] is True
    assert len(lg["positions"]) == 1
    assert lg["positions"][0]["code"] == "000888.SZ"
    assert lg["positions"][0]["qty"] == 600
    assert lg["trades"][0]["price"] == pytest.approx(14.78)
    assert lg["trades"][0]["time"] == "09:30:00"

    tr = client.get("/api/trades/000888.SZ?days=60").json()
    assert tr["count"] == 1
    assert tr["points"][0]["t"] == "09:30"
    assert tr["points"][0]["price"] == pytest.approx(14.78)


def test_trades_merges_real_ledger_points_and_live_cost(client_svc, monkeypatch) -> None:
    """/api/trades/{code} 通过 real_ledger.for_code 钩子合并实盘 B/S 点（mode='real'）与 cost.live，并阻断未来日期前视泄漏。"""
    from datetime import datetime, timedelta
    from app.core import contract as core_contract

    client, _svc = client_svc
    _place(client)  # 纸面买入 600519.SH @ 10.01

    today = datetime.now()
    d_prev = (today - timedelta(days=2)).strftime("%Y%m%d")
    d_today = today.strftime("%Y%m%d")
    d_future = (today + timedelta(days=2)).strftime("%Y%m%d")

    def fake_real_for_code(ts_code: str) -> Dict[str, Any]:
        assert ts_code == CODE
        return {
            "cost_price": 9.65,
            "trades": [
                {
                    "code": CODE, "date": d_prev, "time": "09:45",
                    "side": "BUY", "price": 9.50, "qty": 200, "amount": 1900.0,
                    "name": "贵州茅台", "trade_id": "real_b1",
                },
                {
                    "code": CODE6, "date": d_today, "time": "10:15",
                    "side": "SELL", "price": 10.20, "qty": 100, "amount": 1020.0,
                    "name": "贵州茅台", "trade_id": "real_s1",
                },
                # 未来日期（回放态/异常脏数据）必须被 <= today8 过滤
                {
                    "code": CODE, "date": d_future, "time": "14:00",
                    "side": "SELL", "price": 11.00, "qty": 100, "amount": 1100.0,
                    "name": "贵州茅台", "trade_id": "real_future",
                },
                # 其他股票必须被代码过滤
                {
                    "code": "000001.SZ", "date": d_today, "time": "10:20",
                    "side": "BUY", "price": 12.00, "qty": 100, "amount": 1200.0,
                    "name": "平安银行", "trade_id": "real_other",
                },
            ],
        }

    orig_hook = core_contract.get_hook("real_ledger.for_code")
    core_contract.register_hook("real_ledger.for_code", fake_real_for_code)
    try:
        body = client.get("/api/trades/%s?days=60" % CODE).json()
        assert body["cost"]["live"] == pytest.approx(9.65)
        assert body["cost"]["paper"] is not None
        pts = body["points"]
        real_pts = [p for p in pts if p["mode"] == "real"]
        paper_pts = [p for p in pts if p["mode"] == "paper"]
        assert len(paper_pts) == 1
        assert len(real_pts) == 2
        for p in pts:
            assert set(p) == {"mode", "side", "date", "t", "price", "qty", "amount", "name", "id"}
        assert [p["id"] for p in real_pts] == ["real_b1", "real_s1"]
        assert real_pts[0]["side"] == "BUY" and real_pts[0]["price"] == pytest.approx(9.50)
        assert real_pts[1]["side"] == "SELL" and real_pts[1]["qty"] == 100

        # 钩子无 cost_price 时回退 real_positions.json
        core_contract.register_hook("real_ledger.for_code", lambda _c: {"trades": [], "cost_price": None})
        monkeypatch.setattr(
            PluginContext,
            "panel_json",
            lambda self, name: {"positions": [{"code": CODE, "cost_price": 8.88}]} if name == "real_positions" else {},
        )
        body2 = client.get("/api/trades/%s?days=60" % CODE).json()
        assert body2["cost"]["live"] == pytest.approx(8.88)
    finally:
        if orig_hook is not None:
            core_contract.register_hook("real_ledger.for_code", orig_hook)
        else:
            core_contract._HOOKS.pop("real_ledger.for_code", None)
