# -*- coding: utf-8 -*-
"""app/plugins/sim/tests/test_api.py · /api/p/sim/* 全端点 API、paper.service 双态路由与合规守门测试。"""
from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import sim_clock
from app.core.arch_guard import scan_plugin_source
from app.core.contract import SimContext, get_hook, register_hook
from app.plugins.sim import backend as sim_backend
from app.plugins.sim import matching as sim_matching
from app.plugins.sim import paper_bridge
from app.plugins.sim.tests.test_dojo import _build_dojo_env
from app.plugins.sim.tests.test_replay import _build_replay_fixture

_TZ_SH = _dt.timezone(_dt.timedelta(hours=8))
_TRADING_DT = _dt.datetime(2026, 12, 15, 10, 30, 0, tzinfo=_TZ_SH)


class _StubQuotes:
    def order_quote(self, ts_code: str) -> dict[str, Any]:
        return {
            "code": ts_code,
            "last": 100.0,
            "pre_close": 98.0,
            "limit_up": 107.8,
            "limit_down": 88.2,
            "asks": [{"price": 100.0, "vol": 500}],
            "bids": [{"price": 99.98, "vol": 500}],
            "fresh": True,
            "src": "stub",
        }


def _make_api_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, Any]:
    ctx, _store, _md = _build_replay_fixture(tmp_path, monkeypatch)
    ctx.quotes = _StubQuotes()
    app = FastAPI()
    router = sim_backend.register(ctx)
    app.include_router(router, prefix="/api/p/sim")
    return TestClient(app), ctx


def test_all_live_universe_and_discipline_api_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _TRADING_DT)
    client, ctx = _make_api_client(tmp_path, monkeypatch)

    # 1. GET /bootstrap & /universes & POST /universes
    boot = client.get("/api/p/sim/bootstrap")
    assert boot.status_code == 200 and boot.json()["ok"] is True
    live_uid = boot.json()["active_live"]["uid"]

    lst = client.get("/api/p/sim/universes")
    assert lst.status_code == 200 and len(lst.json()["universes"]) >= 1

    created = client.post("/api/p/sim/universes", json={"name": "短线实验盘", "mode": "live_paper", "initial_cash": 200000})
    assert created.status_code == 200 and created.json()["universe"]["initial_cash"] == 200000.0
    u2 = created.json()["universe"]["uid"]

    # 2. 常规无事前止损买入（10% 仓位）不再被 NO_STOP_LOSS 阻断，直接成交
    prev_ok = client.post(
        f"/api/p/sim/universe/{u2}/order/preview",
        json={"ts_code": "000858.SZ", "side": "BUY", "qty": 200, "order_type": "market"},
    )
    assert prev_ok.status_code == 200 and prev_ok.json()["requires_cooldown"] is False
    assert "NO_STOP_LOSS" not in prev_ok.json()["discipline"]["flag_codes"]

    # 极端风控（单票重仓 >35%，800股 * 100 = 40%）仍触发冷却拦截
    prev_bad = client.post(
        f"/api/p/sim/universe/{u2}/order/preview",
        json={"ts_code": "000858.SZ", "side": "BUY", "qty": 800, "order_type": "market"},
    )
    assert prev_bad.status_code == 200 and prev_bad.json()["requires_cooldown"] is True
    assert "OVER_CONCENTRATED" in prev_bad.json()["discipline"]["flag_codes"]

    blocked = client.post(
        f"/api/p/sim/universe/{u2}/order",
        json={"ts_code": "000858.SZ", "side": "BUY", "qty": 800, "order_type": "market"},
    )
    assert blocked.status_code == 200
    assert blocked.json()["ok"] is False and blocked.json()["needs_confirm"] is True

    # 3. 不填事前止损直接合规下单（一键成交）
    filled = client.post(
        f"/api/p/sim/universe/{u2}/order",
        json={
            "ts_code": "000858.SZ",
            "side": "BUY",
            "qty": 200,
            "order_type": "market",
            "logic_tag": "突破先锋",
            "mood_tag": "冷静",
        },
    )
    assert filled.status_code == 200 and filled.json()["ok"] is True and filled.json()["status"] == "FILLED"

    # 4. 低价限价挂单 → PENDING → 撤单释放冻结资金
    pend = client.post(
        f"/api/p/sim/universe/{u2}/order",
        json={
            "ts_code": "000858.SZ",
            "side": "BUY",
            "qty": 100,
            "order_type": "limit",
            "price": 92.0,
            "stop_loss_1r": 88.5,
        },
    )
    assert pend.status_code == 200 and pend.json()["status"] == "PENDING"
    oid = pend.json()["order"]["order_id"]
    can = client.post(f"/api/p/sim/universe/{u2}/order/{oid}/cancel")
    assert can.status_code == 200 and can.json()["status"] == "CANCELLED"
    assert can.json()["universe"]["frozen_cash"] == 0.0

    # 5. 条件单新增与撤销 + PASS 决策 + 重置
    co = client.post(
        f"/api/p/sim/universe/{u2}/cond_order",
        json={"ts_code": "000858.SZ", "type": "stop_loss", "qty": 200, "trigger_price": 95.0},
    )
    assert co.status_code == 200
    cid = co.json()["cond_order"]["cond_id"]
    co_can = client.post(f"/api/p/sim/universe/{u2}/cond_order/{cid}/cancel")
    assert co_can.status_code == 200 and co_can.json()["status"] == "CANCELLED"

    ps = client.post(f"/api/p/sim/universe/{u2}/pass", json={"note": "震荡观望"})
    assert ps.status_code == 200 and ps.json()["decision"]["action"] == "PASS"

    det = client.get(f"/api/p/sim/universe/{u2}")
    assert det.status_code == 200 and len(det.json()["positions_list"]) == 1

    rst = client.post(f"/api/p/sim/universe/{u2}/reset", json={"initial_cash": 300000})
    assert rst.status_code == 200 and rst.json()["universe"]["cash"] == 300000.0

    # 6. 归因总览 & 错题本 CRUD
    m_add = client.post(
        "/api/p/sim/mistakes",
        json={"ts_code": "000858.SZ", "entry_date": "20250122", "pnl_pct": -4.2, "mistake_tags": ["情绪追高"]},
    )
    assert m_add.status_code == 200
    m_lst = client.get("/api/p/sim/mistakes")
    assert m_lst.status_code == 200 and m_lst.json()["count"] == 1

    ov = client.get("/api/p/sim/analytics/overview")
    assert ov.status_code == 200 and "postmortem_markdown" in ov.json()

    # 7. 删除（逻辑归档）实验舱：支持 POST /delete 与 DELETE 两种调用，删除后从默认列表消失，不存在返回 404
    c_del1 = client.post("/api/p/sim/universes", json={"name": "临时实验舱A", "mode": "live_paper", "initial_cash": 100000})
    assert c_del1.status_code == 200
    uid_del1 = c_del1.json()["universe"]["uid"]
    d_post = client.post(f"/api/p/sim/universe/{uid_del1}/delete")
    assert d_post.status_code == 200 and d_post.json()["ok"] is True and d_post.json()["archived"] is True

    c_del2 = client.post("/api/p/sim/universes", json={"name": "临时实验舱B", "mode": "live_paper", "initial_cash": 100000})
    assert c_del2.status_code == 200
    uid_del2 = c_del2.json()["universe"]["uid"]
    d_verb = client.delete(f"/api/p/sim/universe/{uid_del2}")
    assert d_verb.status_code == 200 and d_verb.json()["ok"] is True and d_verb.json()["archived"] is True

    rem_uids = [u["uid"] for u in client.get("/api/p/sim/universes?mode=live_paper").json()["universes"]]
    assert uid_del1 not in rem_uids and uid_del2 not in rem_uids
    assert client.post("/api/p/sim/universe/nonexistent_uid_404/delete").status_code == 404


def test_dojo_and_replay_api_endpoints_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Dojo API（使用 45 日 6 票丰富夹具）
    dojo_dir = tmp_path / "dojo_env"
    dojo_dir.mkdir(parents=True, exist_ok=True)
    store_d, md_d, _dates = _build_dojo_env(dojo_dir)
    app_d = FastAPI()
    app_d.include_router(sim_backend.register(md_d.ctx), prefix="/api/p/sim")
    cd = TestClient(app_d)

    scs = cd.get("/api/p/sim/dojo/scenarios")
    assert scs.status_code == 200 and len(scs.json()["scenarios"]) == 7

    started = cd.post("/api/p/sim/dojo/start", json={"scenario": "random_blind", "blind": True, "seed": 11})
    assert started.status_code == 200
    duid = started.json()["uid"]
    assert cd.get(f"/api/p/sim/dojo/{duid}").status_code == 200
    assert cd.post(f"/api/p/sim/dojo/{duid}/step", json={"step": "1d"}).status_code == 200
    assert cd.post(f"/api/p/sim/dojo/{duid}/order", json={"side": "BUY", "position_pct": 0.25, "stop_loss_1r": 92.0, "force_override": True}).status_code == 200
    rev = cd.post(f"/api/p/sim/dojo/{duid}/reveal", json={})
    assert rev.status_code == 200 and rev.json()["reveal"]["grade"] in ("S", "A", "B", "C", "D")

    # 2. Replay API
    rep_dir = tmp_path / "replay_env"
    rep_dir.mkdir(parents=True, exist_ok=True)
    client, _ctx = _make_api_client(rep_dir, monkeypatch)
    assert client.get("/api/p/sim/replay/windows").status_code == 200
    assert client.get("/api/p/sim/replay/active").json()["active"] is False

    r_start = client.post("/api/p/sim/replay/start", json={"start_date": "20250122", "campaign_days": 3, "watchlist": ["000858.SZ"]})
    assert r_start.status_code == 200
    sid = r_start.json()["session"]["session_id"]

    assert client.get("/api/p/sim/replay/active").json()["active"] is True
    assert client.post("/api/p/sim/replay/premarket_note", json={"session_id": sid, "lines": ["计划1", "计划2"]}).status_code == 200
    assert client.post("/api/p/sim/replay/watchlist", json={"session_id": sid, "action": "add", "ts_code": "300750.SZ"}).status_code == 200
    assert client.post("/api/p/sim/replay/step", json={"session_id": sid, "target_time": "11:30:00"}).status_code == 200
    assert client.post("/api/p/sim/replay/reveal", json={"session_id": sid}).status_code == 200
    assert client.post("/api/p/sim/replay/next_day", json={"session_id": sid}).status_code == 200
    assert client.post("/api/p/sim/replay/stop", json={"session_id": sid}).status_code == 200
    assert client.get("/api/p/sim/replay/active").json()["active"] is False


def test_paper_service_dual_mode_bridge_and_legacy_import(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _TRADING_DT)
    ctx, store, md = _build_replay_fixture(tmp_path, monkeypatch)
    ctx.quotes = _StubQuotes()

    legacy_sentinel = object()
    router_fn = paper_bridge.register_paper_bridge(ctx, store, md, fallback_hook=lambda: legacy_sentinel)

    # 1. 默认实盘态（未设 PANEL_V2_SIM_TAKEOVER_PAPER）-> 零干扰直接回退旧 paper 服务
    monkeypatch.delenv("PANEL_V2_SIM_TAKEOVER_PAPER", raising=False)
    monkeypatch.delenv("PANEL_V2_PAPER_DIR", raising=False)
    assert paper_bridge.is_live_paper_takeover_enabled() is False
    assert router_fn() is legacy_sentinel

    # 2. 显式 PANEL_V2_SIM_TAKEOVER_PAPER=1 且未设 PANEL_V2_PAPER_DIR -> 接管实盘至 live_default
    monkeypatch.setenv("PANEL_V2_SIM_TAKEOVER_PAPER", "1")
    assert paper_bridge.is_live_paper_takeover_enabled() is True
    svc_live = router_fn()
    assert isinstance(svc_live, paper_bridge.SimPaperServiceAdapter)
    assert svc_live.uid == paper_bridge.DEFAULT_LIVE_UID
    assert svc_live.trade_mode() == "paper" and svc_live.live_order_enabled() is False
    placed = svc_live.place("000858.SZ", "buy", 100, order_type="market", quote=_StubQuotes().order_quote("000858.SZ"))
    assert placed["order"]["status"] == "FILLED"
    assert (Path(svc_live.state_dir) / "paper_account.json").is_file()
    assert len(svc_live.broker.load_trades()) == 1

    # 2b. 即使显式开启接管，但设置了测试隔离目录 PANEL_V2_PAPER_DIR -> 仍回退旧 paper 零干扰单测
    monkeypatch.setenv("PANEL_V2_PAPER_DIR", str(tmp_path / "isolated_paper"))
    assert paper_bridge.is_live_paper_takeover_enabled() is False
    assert router_fn() is legacy_sentinel

    # 2c. 显式关闭接管开关 -> 零缝隙回退旧 paper 服务
    monkeypatch.delenv("PANEL_V2_PAPER_DIR", raising=False)
    monkeypatch.setenv("PANEL_V2_SIM_TAKEOVER_PAPER", "0")
    assert router_fn() is legacy_sentinel

    # 3. 回放态即使接管开关为 0 且存在 PANEL_V2_PAPER_DIR 也永远自动路由至当前活跃战役宇宙！
    monkeypatch.setenv("PANEL_V2_PAPER_DIR", str(tmp_path / "isolated_paper"))
    from app.plugins.sim import replay as _rep

    sess, _ = _rep.start_campaign(store, md, start_date="20250122", watchlist=["000858.SZ"])
    with sim_clock.use_sim_context(SimContext(mode="replay", session_id=sess["session_id"], as_of_date="20250122", as_of_time="10:30:00")):
        svc_rep = router_fn()
        assert isinstance(svc_rep, paper_bridge.SimPaperServiceAdapter)
        assert svc_rep.uid == sess["session_id"] and svc_rep.is_replay_mode is True
        rep_order = svc_rep.place("000858.SZ", "buy", 200, order_type="market")
        assert rep_order["order"]["status"] == "FILLED"
        assert svc_rep.available_qty("000858.SZ") == 0  # 当日买入 T+1 锁定

    # 4. 只读导入旧 paper_trades.json（原文件零修改 + 重复导入幂等去重）
    leg_dir = tmp_path / "legacy_paper"
    leg_dir.mkdir()
    leg_file = leg_dir / "paper_trades.json"
    leg_payload = {
        "schema_version": "1.0.0",
        "trades": [
            {
                "paper_order_id": "PP20250121-0001",
                "ts_code": "000858.SZ",
                "name": "五粮液",
                "side": "BUY",
                "qty": 100,
                "filled_qty": 100,
                "filled_price": 100.0,
                "filled_amount": 10000.0,
                "fee": 1.1,
                "status": "FILLED",
                "created_at": "2025-01-21 10:00:00",
            },
            {
                "paper_order_id": "PP20250122-0002",
                "ts_code": "000858.SZ",
                "name": "五粮液",
                "side": "SELL",
                "qty": 100,
                "filled_qty": 100,
                "filled_price": 105.0,
                "filled_amount": 10500.0,
                "fee": 6.4,
                "status": "FILLED",
                "created_at": "2025-01-22 14:00:00",
            },
        ],
    }
    raw_bytes = json.dumps(leg_payload, ensure_ascii=False).encode("utf-8")
    leg_file.write_bytes(raw_bytes)
    res1 = paper_bridge.import_legacy_paper(store, md, legacy_dir=leg_dir, create_new=True)
    assert res1["ok"] is True and res1["imported_count"] == 2
    assert leg_file.read_bytes() == raw_bytes  # 旧目录一字节未动！
    res2 = paper_bridge.import_legacy_paper(store, md, target_uid=res1["uid"], legacy_dir=leg_dir)
    assert res2["imported_count"] == 0 and res2["skipped_count"] == 2


def test_shadow_check_declared_routes_and_compliance_gates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import tools.cutover_gate as cg
    import tools.shadow_check as sc

    # 1. 验证 FastAPI 实际挂载的全部 /api/p/sim/* 路径均已登记在 DECLARED_NEW_ROUTES
    ctx, _store, _md = _build_replay_fixture(tmp_path, monkeypatch)
    app = FastAPI()
    app.include_router(sim_backend.register(ctx), prefix="/api/p/sim")
    mounted = {r.path for r in app.routes if getattr(r, "path", "").startswith("/api/p/sim")}
    missing = sorted(mounted - set(sc.DECLARED_NEW_ROUTES))
    assert not missing, f"以下 /api/p/sim 路由未登记到 tools/shadow_check.py::DECLARED_NEW_ROUTES: {missing}"

    # 2. 验证 sim 插件全部非测试 .py 零 AST 架构违规 & 零禁用写代码子串
    sim_dir = Path(__file__).resolve().parents[1]
    all_hits: set[tuple[str, str, str]] = set()
    for py in sorted(sim_dir.glob("*.py")):
        src = py.read_text(encoding="utf-8")
        all_hits.update(scan_plugin_source(src, f"app/plugins/sim/{py.name}", "sim", {"thermometer"}, {"sim", "paper", "thermometer"}))
    assert not all_hits, f"发现架构守门违规: {sorted(all_hits)}"

    rows: list[dict[str, Any]] = []
    cg._check_no_write_code(rows)
    sim_hits = [h for h in str((rows[0] if rows else {}).get("detail") or "").split("; ") if h.startswith("sim/")]
    assert rows and not sim_hits, rows[0]


def test_frozen_paper_routes_work_through_sim_adapter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """验证冻结的 /api/order/place、/api/ledger、/api/paper_account、/api/trades/{code} 三态路由：
    1) 默认实盘态零干扰旧 paper（直通原 fallback）；
    2) 回放态无需环境变量即自动接管至活跃 tm_campaign 战役宇宙；
    3) 显式 PANEL_V2_SIM_TAKEOVER_PAPER=1（未设 PANEL_V2_PAPER_DIR）接管实盘至 live_default。
    """
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _TRADING_DT)
    from app.plugins.paper import backend as paper_backend
    from app.plugins.sim import replay as _rep

    ctx, store, md = _build_replay_fixture(tmp_path, monkeypatch)
    q_stub = _StubQuotes()
    q_stub.to_ts_code = lambda raw: raw
    q_stub.normalize = lambda raw: "sz" + str(raw).split(".")[0]
    q_stub.order_metrics = lambda glb: {"atr14": 2.5, "ma5": 101.0}
    ctx.quotes = q_stub

    # 构造一个最小旧 paper 兜底桩，验证默认实盘态直通旧 paper 且不被 sim 劫持
    legacy_calls: list[str] = []

    class _LegacyPaperStub:
        def __init__(self) -> None:
            self.state_dir = str(tmp_path / "legacy_paper_dir")
            self.signal_provider = None
            self._session_ok = lambda: True
            self.broker = type("_B", (), {"load_trades": lambda _s: []})()

        def wanted_codes(self) -> list[str]:
            return []

        def on_quotes(self, _q: Any) -> None:
            return None

        def account(self) -> dict[str, Any]:
            legacy_calls.append("account")
            return {"initial_cash": 123456.0, "cash": 123456.0, "realized_pnl": 0.0, "positions": {}}

        def list_conditions(self) -> list[Any]:
            return []

        def list_orders(self) -> list[Any]:
            return []

        def valuation_quote_map(self, _codes: Any) -> dict[str, Any]:
            return {}

        def frozen_cash(self) -> float:
            return 0.0

        def frozen_qty(self, _code: str) -> int:
            return 0

    legacy_stub = _LegacyPaperStub()
    router_fn = paper_bridge.register_paper_bridge(ctx, store, md, fallback_hook=lambda: legacy_stub)

    app = FastAPI()

    class _PaperProxyCtx:
        def __init__(self, base_ctx: Any, rfn: Any) -> None:
            self._base = base_ctx
            self._rfn = rfn
            self.quotes = base_ctx.quotes
            self.sim = sim_clock
            self.feed = type("_F", (), {"set_interest_provider": lambda *a, **k: None, "ensure": lambda *a, **k: None, "add_listener": lambda *a, **k: None, "status": lambda *a, **k: {"ok": True}})()
            self.logger = type("_L", (), {"warning": lambda *a, **k: None})()

        @property
        def paper(self) -> Any:
            return self._rfn()

        def json_read(self, name: str) -> Any:
            return self._base.json_read(name)

        def panel_json(self, name: str) -> Any:
            raise FileNotFoundError(name)

    pctx = _PaperProxyCtx(ctx, router_fn)
    app.include_router(paper_backend.register(pctx), prefix="/api")
    tc = TestClient(app)

    # ---- 场景 1：默认实盘态不干扰旧 paper ----
    monkeypatch.delenv("PANEL_V2_SIM_TAKEOVER_PAPER", raising=False)
    monkeypatch.delenv("PANEL_V2_PAPER_DIR", raising=False)
    r_leg_default = tc.get("/api/ledger?mode=paper")
    assert r_leg_default.status_code == 200 and r_leg_default.json()["ok"] is True
    assert r_leg_default.json()["account"]["cash"] == 123456.0
    assert legacy_calls  # 确由旧 paper 处理，零干扰

    # ---- 场景 2：回放态自动接管 /api/ledger & /api/order/place（无需接管开关） ----
    sess, _ = _rep.start_campaign(store, md, start_date="20250122", initial_cash=500000.0, watchlist=["000858.SZ"])
    with sim_clock.use_sim_context(SimContext(mode="replay", session_id=sess["session_id"], as_of_date="20250122", as_of_time="10:30:00")):
        r_rep_place = tc.post("/api/order/place", json={"code": "000858.SZ", "side": "buy", "qty": 200, "order_type": "market"})
        assert r_rep_place.status_code == 200 and r_rep_place.json()["ok"] is True

        r_rep_led = tc.get("/api/ledger?mode=paper")
        assert r_rep_led.status_code == 200 and r_rep_led.json()["ok"] is True
        assert len(r_rep_led.json()["positions"]) == 1
        assert r_rep_led.json()["positions"][0]["qty"] == 200
        assert r_rep_led.json()["positions"][0]["available_qty"] == 0  # 回放当日买入 T+1 锁仓

        r_rep_acct = tc.get("/api/paper_account")
        assert r_rep_acct.status_code == 200 and len(r_rep_acct.json()["positions_list"]) == 1

    # ---- 场景 3：显式 PANEL_V2_SIM_TAKEOVER_PAPER=1 实盘接管至 live_default ----
    monkeypatch.setenv("PANEL_V2_SIM_TAKEOVER_PAPER", "1")
    monkeypatch.delenv("PANEL_V2_PAPER_DIR", raising=False)

    r_place = tc.post("/api/order/place", json={"code": "000858.SZ", "side": "buy", "qty": 100, "order_type": "market"})
    assert r_place.status_code == 200 and r_place.json()["ok"] is True

    r_acct = tc.get("/api/paper_account")
    assert r_acct.status_code == 200
    assert len(r_acct.json()["positions_list"]) == 1
    assert r_acct.json()["positions_list"][0]["qty"] == 100

    r_led = tc.get("/api/ledger?mode=paper")
    assert r_led.status_code == 200 and r_led.json()["ok"] is True
    assert len(r_led.json()["positions"]) == 1
    assert r_led.json()["positions"][0]["qty"] == 100

    r_tr = tc.get("/api/trades/000858.SZ?days=30")
    assert r_tr.status_code == 200 and r_tr.json()["count"] == 1


def test_v2_api_new_endpoints_x_sim_universe_and_include_paper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """端到端验证 V2 新增 8 条 HTTP 路由、X-Sim-Universe 实验宇宙路由与 analytics?include_paper=1 只读聚合。"""
    # 1. Dojo 新增 6 条路由
    dojo_dir = tmp_path / "dojo_v2"
    dojo_dir.mkdir(parents=True, exist_ok=True)
    _sd, md_d, dates = _build_dojo_env(dojo_dir)
    app_d = FastAPI()
    app_d.include_router(sim_backend.register(md_d.ctx), prefix="/api/p/sim")
    cd = TestClient(app_d)

    st_r = cd.post(
        "/api/p/sim/dojo/start",
        json={"mode": "intraday", "blind": False, "ts_code": "300750.SZ", "start_date": dates[22], "base_pos_pct": 50},
    )
    assert st_r.status_code == 200
    duid = st_r.json()["uid"]

    assert cd.get(f"/api/p/sim/dojo/{duid}/kline?period=d&limit=40").json()["version"] == "kline-2"
    assert cd.get(f"/api/p/sim/dojo/{duid}/intraday").json()["session"]["slot_count"] == 241
    cp_r = cd.post(f"/api/p/sim/dojo/{duid}/checkpoint", json={"label": "起点"})
    assert cp_r.status_code == 200 and cp_r.json()["checkpoint"]["label"] == "起点"
    rs_r = cd.post(f"/api/p/sim/dojo/{duid}/restore", json={})
    assert rs_r.status_code == 200
    co_r = cd.post(f"/api/p/sim/dojo/{duid}/cond_order", json={"type": "stop_loss", "qty": 100, "trigger_price": 180.0})
    assert co_r.status_code == 200 and co_r.json()["ok"] is True
    cid = co_r.json()["cond_order"]["cond_id"]
    cc_r = cd.post(f"/api/p/sim/dojo/{duid}/cond_order/{cid}/cancel")
    assert cc_r.status_code == 200 and cc_r.json()["status"] == "CANCELLED"

    # 2. Replay 新增 2 条路由（/replay/jump_anomaly & /replay/flush）+ Turbo fast 步进
    rep_dir = tmp_path / "rep_v2"
    rep_dir.mkdir(parents=True, exist_ok=True)
    client, ctx = _make_api_client(rep_dir, monkeypatch)
    r_st = client.post("/api/p/sim/replay/start", json={"start_date": "20250122", "watchlist": ["000858.SZ"]})
    assert r_st.status_code == 200
    sid = r_st.json()["session"]["session_id"]

    s_fast = client.post("/api/p/sim/replay/step", json={"session_id": sid, "delta_min": 1, "fast": True, "ignore_breakpoints": True})
    assert s_fast.status_code == 200 and s_fast.json()["persisted"] is False
    fl = client.post("/api/p/sim/replay/flush", json={"session_id": sid})
    assert fl.status_code == 200 and fl.json()["flushed"] is True
    ja = client.post("/api/p/sim/replay/jump_anomaly", json={"session_id": sid})
    assert ja.status_code == 200 and ja.json()["ok"] is True

    # 3. X-Sim-Universe 实验宇宙路由（默认实盘零干扰旧 paper，仅带非默认 session_id 时切实验宇宙）
    exp_u = client.post("/api/p/sim/universes", json={"name": "反核实验", "mode": "live_paper", "initial_cash": 300000}).json()["universe"]["uid"]
    from app.plugins.sim.market_data import SimMarketData
    from app.plugins.sim.store import SimStore

    store_v = SimStore(ctx=ctx)
    legacy_obj = object()
    router_fn = paper_bridge.register_paper_bridge(ctx, store_v, SimMarketData(ctx=ctx), fallback_hook=lambda: legacy_obj)
    monkeypatch.delenv("PANEL_V2_SIM_TAKEOVER_PAPER", raising=False)
    assert router_fn() is legacy_obj
    with sim_clock.use_sim_context(SimContext(mode="live", session_id=exp_u)):
        svc_exp = router_fn()
        assert isinstance(svc_exp, paper_bridge.SimPaperServiceAdapter)
        assert svc_exp.uid == exp_u and svc_exp.is_replay_mode is False

    # 4. analytics/overview?include_paper=1 只读聚合旧 paper_trades.json
    leg_dir = tmp_path / "leg_paper"
    leg_dir.mkdir()
    leg_file = leg_dir / "paper_trades.json"
    raw_bytes = json.dumps({
        "trades": [
            {"paper_order_id": "L1", "ts_code": "000858.SZ", "name": "五粮液", "side": "BUY", "filled_qty": 100, "filled_price": 100.0, "status": "FILLED", "created_at": "2025-01-21 10:00:00"},
            {"paper_order_id": "L2", "ts_code": "000858.SZ", "name": "五粮液", "side": "SELL", "filled_qty": 100, "filled_price": 110.0, "status": "FILLED", "created_at": "2025-01-22 14:00:00"},
        ]
    }).encode("utf-8")
    leg_file.write_bytes(raw_bytes)
    monkeypatch.setenv("PANEL_V2_PAPER_DIR", str(leg_dir))

    ov0 = client.get("/api/p/sim/analytics/overview?include_paper=0").json()
    assert ov0["paper_trades_available"] is True and ov0["paper_merged_exec_count"] == 0
    ov1 = client.get("/api/p/sim/analytics/overview?include_paper=1").json()
    assert ov1["paper_merged_exec_count"] == 2
    assert any(rt.get("source_mode") == "legacy_paper" for rt in ov1["round_trips"])
    assert leg_file.read_bytes() == raw_bytes  # 只读零改动

