# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_arena_lifecycle_invariants.py · Arena 全天候状态机、防穿越与协议闭环回归测试。

覆盖实盘与回放 6 组核心不变量（零 create_app()，直连真实 sim / news / sector / agent_arena 插件路由）：
1. 实盘全天时钟状态机：
   - 08:55 首次唤醒滚日 -> 09:00 / 09:25 连续 record_pass 时间戳真实递增不冻结；
   - 12:30 午休预埋限价卖单进入 account.pending_orders 并冻结可卖仓位；
   - 13:01 开盘现价越过限价，经 wake_loop / get_account_state 自动驱动撮合成交并解冻；
   - 09:22 集合竞价禁撤期 cancel_order 返回 409 cancel_locked，连续竞价期 cancel_order 撤单解冻；
   - 15:05 收盘后未成交 tif='DAY' 挂单自动置为 EXPIRED 并释放冻结资金/仓位。
2. 回放态防未来快讯穿越（PIT）：
   - Day-002 08:30 无参 get_news_brief（走 /latest + /list）与有参 get_news_brief / get_stock_brief
     严禁漏出同日盘后或 Day-003 未来快讯（即使库中混有跨日归属脏行亦双层截断）。
3. 回放态缺失静态主线产物时合成实时主线榜（mainline_top 非空且含贡献龙头），盘中静态库滞后显式标 stale。
4. compact=True / sections=[...] 省 Token 裁剪契约。
5. 战役前后端默认明牌（blind_mode=False，不遮挡股票与板块真名）。
6. 工具表、说明书（cancel_and_tif）、新手靶场（drill_cancel）与 Python SDK（cancel_order）三处契约对齐。
"""
from __future__ import annotations

import datetime as _dt
import json
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import sim_clock
from app.core.contract import SimContext
from app.plugins.agent_arena import backend as aa_plugin_backend, companion as aa_companion, derby as aa_derby
from app.plugins.news import backend as news_backend
from app.plugins.sector import backend as sector_backend
from app.plugins.sim import backend as sim_backend, matching as sim_matching
from app.plugins.sim.tests.test_replay import _build_replay_fixture
from tools.agent_arena.auth import ArenaError, AuthManager
from tools.agent_arena.mcp_server import ALL_TOOL_NAMES, dispatch_tool_call
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.service import ArenaService
from tools.agent_arena.storage import ArenaStorage, TZ_SH, estimate_tokens
from tools.agent_arena.wake_loop import run_once as wake_run_once


class _ClockBox:
    def __init__(self, dt_val: _dt.datetime) -> None:
        self.now = dt_val


class _DynamicQuotes:
    def __init__(self, clock: _ClockBox) -> None:
        self.clock = clock
        self.prices: dict[str, float] = {"600256.SH": 7.98}
        self.prev_closes: dict[str, float] = {"600256.SH": 7.89}
        self.fresh: bool = True

    def order_quote(self, ts_code: str) -> dict[str, Any]:
        px = float(self.prices.get(ts_code, 10.0))
        pc = float(self.prev_closes.get(ts_code, px))
        lu = round(pc * 1.10, 2)
        ld = round(pc * 0.90, 2)
        return {
            "code": ts_code,
            "last": px,
            "pre_close": pc,
            "prev_close": pc,
            "limit_up": lu,
            "limit_down": ld,
            "quote_time": self.clock.now.strftime("%H:%M:%S"),
            "asks": [{"price": px, "vol": 500}],
            "bids": [{"price": px, "vol": 500}],
            "fresh": self.fresh,
            "src": "dynamic_stub",
        }


def _make_asgi_panel_client(app: FastAPI) -> PanelClient:
    tc = TestClient(app)

    def _transport_handler(request: httpx.Request) -> httpx.Response:
        resp = tc.request(
            request.method,
            str(request.url.raw_path.decode("ascii")),
            content=request.content,
            headers=dict(request.headers),
        )
        return httpx.Response(resp.status_code, headers=dict(resp.headers), content=resp.content)

    hc = httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(_transport_handler))
    return PanelClient(base_url="http://127.0.0.1:8810", cache_ttl_s=0.0, http_client=hc)


def test_full_day_live_order_lifecycle_pass_timestamps_cancel_and_close_expiry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _ClockBox(_dt.datetime(2026, 12, 22, 8, 55, 12, tzinfo=TZ_SH))
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: clock.now)

    ctx, sim_store, _ = _build_replay_fixture(tmp_path, monkeypatch)
    quotes = _DynamicQuotes(clock)
    ctx.quotes = quotes

    app = FastAPI()
    app.include_router(sim_backend.register(ctx), prefix="/api/p/sim")
    app.get("/api/p/amv/summary")(lambda: {"trade_date": "2026-12-22", "asof": "2026-12-22 13:01:00", "regime": {"state": "空"}, "position_cap": {"final_pct": 20}, "breadth": {"up": 1500, "down": 3500}})
    app.get("/api/p/emotion/meta")(lambda: {"ok": True, "asof": "20261222", "score": 32.0, "stage": "退潮", "is_live": True})
    app.get("/api/panic")(lambda: {"ok": True, "asof": "2026-12-22 13:01:00", "value": 28.0, "state": "正常", "series": [{"date": f"202612{i:02d}", "value": 40.0 + i} for i in range(1, 16)]})
    app.get("/api/p/kline/bars/{ts}")(lambda ts: {"code": ts, "bars": [{"date": "20261221", "close": 7.89}, {"date": "20261222", "close": quotes.prices.get(ts, 7.98)}]})
    app.get("/api/p/kline/quote5/{ts}")(lambda ts: quotes.order_quote(ts))
    app.get("/api/p/kline/volume_profile/{ts}")(lambda ts: {"asof": "2026-12-22", "total_v": 1000, "buckets": [1, 2, 3]})
    app.get("/api/f10_brief/{ts}")(lambda ts: {"code": ts, "pe_ttm": 11.2, "pb_mrq": 1.3, "gd_plans": [{"who": "大股东A", "detail": "长文本" * 30}]})
    app.get("/api/p/news/list")(lambda: {"ok": True, "rows": []})

    panel = _make_asgi_panel_client(app)
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    svc = ArenaService(storage, auth, panel, now_fn=lambda: clock.now)

    _, tok = auth.create_seat("xiaoqiao", "狙击游资猫", style_profile="short_term")
    ck = svc.arena_checkin(tok, skip_tutorial=True)
    uid = ck["sim_uid"]
    ep = ck["session_epoch"]

    # 预置前一日（20261221）已建仓的 2400 股 600256.SH（今日 T+1 已解锁可卖）
    st = sim_store.get_universe(uid)
    assert st is not None
    st["trade_date"] = "20261221"
    st["sim_time"] = "15:00:00"
    st["initial_cash"] = 500000.0
    st["cash"] = 480605.87
    st["positions"] = {
        "600256.SH": {
            "ts_code": "600256.SH", "name": "广汇能源", "qty": 2400, "available_qty": 0, "frozen_qty": 0,
            "avg_cost": 8.0809, "last_price": 7.89, "market_value": 18936.0, "stop_loss_1r": 7.80,
            "lots": [{"buy_date": "20261221", "qty": 2400, "cost_price": 8.0809, "locked": True, "stop_loss_1r": 7.80}],
        }
    }
    sim_store.save_universe(st)

    # 1) 08:55 首次查账触发滚日（解锁 2400 股 available_qty），随后 09:00 与 09:25 两次 PASS 时间戳必须等于各自真实时间！
    acct_0855 = svc.get_account_state(tok)
    assert acct_0855["account"]["positions"][0]["available_qty"] == 2400

    clock.now = _dt.datetime(2026, 12, 22, 9, 0, 18, tzinfo=TZ_SH)
    p1 = svc.record_pass(tok, session_epoch=ep, reason="09:00 晨读等待集合竞价承接信号确认")
    # 09:18 预埋一笔高价卖单 -> 09:22 早盘集合竞价禁撤期撤单返回 409 cancel_locked -> 09:25:10 撤单解冻
    clock.now = _dt.datetime(2026, 12, 22, 9, 18, 0, tzinfo=TZ_SH)
    svc.get_stock_brief(tok, ts_code="600256.SH", compact=True)
    pre_ord = svc.place_order(
        tok, session_epoch=ep, ts_code="600256.SH", side="SELL", qty=600, price=8.30,
        order_type="limit", allow_stale_limit=True, stop_loss_1r=7.80, horizon="1-3d",
        thesis="早盘集合竞价前预挂高价冲高止盈单测试09:22禁撤保护",
    )
    pre_oid = pre_ord["order"]["order_id"]
    clock.now = _dt.datetime(2026, 12, 22, 9, 22, 15, tzinfo=TZ_SH)
    with pytest.raises(ArenaError) as lock_am:
        svc.cancel_order(tok, session_epoch=ep, order_id=pre_oid, reason="09:22竞价禁撤期试撤")
    assert lock_am.value.status_code == 409 and lock_am.value.error_code == "cancel_locked"

    clock.now = _dt.datetime(2026, 12, 22, 9, 25, 21, tzinfo=TZ_SH)
    assert svc.cancel_order(tok, session_epoch=ep, order_id=pre_oid, reason="09:25竞价结束撤回")["status"] == "CANCELLED"
    p2 = svc.record_pass(tok, session_epoch=ep, reason="09:25 竞价平开不追高，开盘半小时看能否收复8.07")
    assert p1["decision"]["ts"] == "2026-12-22 09:00:18"
    assert p2["decision"]["ts"] == "2026-12-22 09:25:21"

    # 2) 12:30 午休挂出限价卖单 1200 @ 7.96 -> PENDING + 冻结 1200 股，且 pending_orders 明细可见
    clock.now = _dt.datetime(2026, 12, 22, 12, 30, 31, tzinfo=TZ_SH)
    quotes.prices["600256.SH"] = 7.98
    svc.get_stock_brief(tok, ts_code="600256.SH", compact=True)
    lunch_ord = svc.place_order(
        tok, session_epoch=ep, ts_code="600256.SH", side="SELL", qty=1200, price=7.96,
        order_type="limit", allow_stale_limit=True, stop_loss_1r=7.80, horizon="1-3d",
        thesis="上午未收复8.07，午休预埋减仓一半留1200股看7.80防守",
    )
    assert lunch_ord["status"] == "PENDING"
    lunch_oid = lunch_ord["order"]["order_id"]

    acct_lunch = svc.get_account_state(tok)
    assert acct_lunch["account"]["pending_orders_count"] == 1
    assert acct_lunch["account"]["pending_orders"][0]["order_id"] == lunch_oid
    assert acct_lunch["account"]["positions"][0]["available_qty"] == 1200
    assert acct_lunch["account"]["positions"][0]["frozen_qty"] == 1200

    # 3) 13:01 下午开盘价格涨至 8.05 (> 7.96)，后台哨兵 wake_loop 巡检（无 QMT 整推依赖）自动驱动挂单撮合成交！
    clock.now = _dt.datetime(2026, 12, 22, 13, 1, 5, tzinfo=TZ_SH)
    quotes.prices["600256.SH"] = 8.05
    wake_run_once(storage, panel, now=clock.now, include_fixed_pulses=False)

    acct_1301 = svc.get_account_state(tok)
    assert acct_1301["account"]["pending_orders_count"] == 0
    assert acct_1301["account"]["pending_orders"] == []
    assert acct_1301["account"]["positions"][0]["qty"] == 1200
    assert acct_1301["account"]["positions"][0]["available_qty"] == 1200
    assert acct_1301["account"]["positions"][0]["frozen_qty"] == 0

    # 4) 13:30 挂一笔高价卖单 600 @ 8.20（暂不成交），14:10 连续竞价期撤单立即解冻（时间严格单调递增）
    clock.now = _dt.datetime(2026, 12, 22, 13, 30, 0, tzinfo=TZ_SH)
    hi_ord = svc.place_order(
        tok, session_epoch=ep, ts_code="600256.SH", side="SELL", qty=600, price=8.20,
        order_type="limit", stop_loss_1r=7.80, horizon="1-3d",
        thesis="冲高8.20压力位分批止盈挂单测试撤单链路",
    )
    assert hi_ord["status"] == "PENDING"
    hi_oid = hi_ord["order"]["order_id"]
    assert svc.get_account_state(tok)["account"]["positions"][0]["available_qty"] == 600

    clock.now = _dt.datetime(2026, 12, 22, 14, 10, 0, tzinfo=TZ_SH)
    can_res = dispatch_tool_call(svc, "cancel_order", tok, {"session_epoch": ep, "order_id": hi_oid, "reason": "盘口未放量撤回重议"})
    assert can_res["ok"] is True and can_res["status"] == "CANCELLED" and can_res["pending_orders_count"] == 0
    assert svc.get_account_state(tok)["account"]["positions"][0]["available_qty"] == 1200

    # 5) 14:30 再挂一笔日内有效未成交单 -> 14:58 收盘竞价禁撤期返回 409 -> 15:05 收盘后自动置为 EXPIRED 并释放全部 1200 股！
    clock.now = _dt.datetime(2026, 12, 22, 14, 30, 0, tzinfo=TZ_SH)
    eod_ord = svc.place_order(
        tok, session_epoch=ep, ts_code="600256.SH", side="SELL", qty=600, price=8.20,
        order_type="limit", stop_loss_1r=7.80, horizon="1-3d",
        thesis="测试tif=DAY日内挂单在15:00收盘后自动过期解冻",
    )
    assert eod_ord["status"] == "PENDING"
    assert svc.get_account_state(tok)["account"]["pending_orders_count"] == 1

    clock.now = _dt.datetime(2026, 12, 22, 14, 58, 0, tzinfo=TZ_SH)
    with pytest.raises(ArenaError) as lock_pm:
        svc.cancel_order(tok, session_epoch=ep, order_id=eod_ord["order"]["order_id"], reason="14:58尾盘竞价试撤")
    assert lock_pm.value.status_code == 409 and lock_pm.value.error_code == "cancel_locked"

    clock.now = _dt.datetime(2026, 12, 22, 15, 5, 0, tzinfo=TZ_SH)
    acct_post = svc.get_account_state(tok)
    assert acct_post["account"]["pending_orders_count"] == 0
    assert acct_post["account"]["positions"][0]["available_qty"] == 1200
    assert acct_post["account"]["positions"][0]["frozen_qty"] == 0


def test_replay_news_pit_strict_cutoff_and_synthesized_mainline(tmp_path: Path) -> None:
    # 构造含跨日与未来快讯的真实 news.db（含 trade_date 归属跨日的盘后公告）
    news_db = tmp_path / "news.db"
    conn = sqlite3.connect(str(news_db))
    conn.executescript("""
        CREATE TABLE news_raw (
            uid TEXT PRIMARY KEY, source TEXT, source_id TEXT, source_ts INTEGER,
            trade_date TEXT, time_text TEXT, fetched_at TEXT, parse_warn INTEGER DEFAULT 0,
            title TEXT DEFAULT '', content TEXT DEFAULT '', url TEXT DEFAULT '',
            source_level TEXT DEFAULT '', source_sort TEXT DEFAULT '',
            stocks_json TEXT DEFAULT '[]', stock_codes TEXT DEFAULT '', stock_names TEXT DEFAULT '',
            raw_json TEXT DEFAULT '{}', first_run_id TEXT);
        CREATE TABLE news_tag (uid TEXT PRIMARY KEY, norm_title TEXT, usability TEXT,
            usability_reason TEXT, flags TEXT, rule_version TEXT, tagged_at TEXT);
        CREATE TABLE news_group (group_id INTEGER PRIMARY KEY AUTOINCREMENT, group_key TEXT,
            norm_title TEXT, first_uid TEXT, first_source_ts INTEGER, member_count INTEGER, created_at TEXT);
        CREATE TABLE news_group_member (uid TEXT PRIMARY KEY, group_id INTEGER, added_at TEXT);
        CREATE TABLE source_state (source TEXT PRIMARY KEY, cursor TEXT, cursor_ts INTEGER, status TEXT,
            status_reason TEXT, consecutive_failures INTEGER, last_success_at TEXT, last_nonempty_at TEXT,
            last_error_at TEXT, last_error TEXT, last_run_id TEXT, updated_at TEXT);
    """)
    ts_d1_close = int(_dt.datetime(2026, 12, 4, 15, 30, tzinfo=TZ_SH).timestamp())
    ts_d2_pre = int(_dt.datetime(2026, 12, 7, 8, 20, tzinfo=TZ_SH).timestamp())
    ts_d2_evening = int(_dt.datetime(2026, 12, 7, 18, 40, tzinfo=TZ_SH).timestamp())
    ts_d3_evening = int(_dt.datetime(2026, 12, 8, 19, 10, tzinfo=TZ_SH).timestamp())
    for uid, sts, td, title, codes in (
        ("cls:d1", ts_d1_close, "20261204", "周五盘后：光模块龙头获海外追加订单", "300308"),
        ("cls:d2_ok", ts_d2_pre, "20261207", "周一早间：中际旭创产能利用率维持满载", "300308"),
        ("cls:d2_leak", ts_d2_evening, "20261207", "周一盘后剧透：晚间18:40突发大额减持公告", "300308"),
        ("cls:d3_leak", ts_d3_evening, "20261208", "周二盘后剧透：算力订单超200亿元大超预期", "300308"),
    ):
        conn.execute(
            "INSERT INTO news_raw(uid,source,source_id,source_ts,trade_date,time_text,fetched_at,title,content,stock_codes) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (uid, "cls", uid, sts, td, "", "2026-12-08T20:00:00+08:00", title, title, codes),
        )
        conn.execute("INSERT INTO news_tag(uid,usability,rule_version) VALUES(?,?,?)", (uid, "U1", "u2.1"))
    conn.commit()
    conn.close()

    # 构造最小 amv_board.db + ths_board.db 用于测试回放态无静态主线文件时的实时合成主线榜
    amv_db = tmp_path / "amv_board.db"
    ca = sqlite3.connect(str(amv_db))
    ca.execute("CREATE TABLE daily_total(date TEXT PRIMARY KEY, total REAL)")
    ca.executemany("INSERT INTO daily_total VALUES(?,?)", [("2026-12-03", 1e12), ("2026-12-04", 1.1e12), ("2026-12-08", 1.3e12)])
    ca.execute("CREATE TABLE sector_meta(level TEXT, code TEXT, name TEXT, l1 TEXT, exclude INT DEFAULT 0, is_unmap INT DEFAULT 0, level_num INT, ord INT)")
    ca.execute("INSERT INTO sector_meta VALUES('L2','881129.TI','通信设备','通信',0,0,2,1)")
    ca.execute("CREATE TABLE sector_daily(date TEXT, level TEXT, code TEXT, name TEXT, amv REAL, share REAL, rank INT)")
    ca.executemany("INSERT INTO sector_daily VALUES(?,?,?,?,?,?,?)", [
        ("2026-12-04", "L2", "881129.TI", "通信设备", 5e10, 0.05, 1),
        ("2026-12-08", "L2", "881129.TI", "未来剧透板块", 9e10, 0.09, 1),
    ])
    ca.execute("CREATE TABLE board_flow(date TEXT, board_code TEXT, close REAL, flow_calc REAL, flow_main REAL)")
    ca.executemany("INSERT INTO board_flow VALUES(?,?,?,?,?)", [
        ("2026-12-03", "881129.TI", 100.0, 2.0, 1000.0),
        ("2026-12-04", "881129.TI", 103.0, 5.0, 3000.0),
    ])
    ca.execute("CREATE TABLE stock_top(date TEXT, sector_code TEXT, stock_code TEXT, stock_name TEXT, amt REAL, contrib REAL, rank INT)")
    ca.execute("INSERT INTO stock_top VALUES('2026-12-04','881129.TI','300308.SZ','中际旭创',1.2e10,0.35,1)")
    ca.commit()
    ca.close()

    ths_db = tmp_path / "ths_board.db"
    ct = sqlite3.connect(str(ths_db))
    ct.execute("CREATE TABLE board(code TEXT, name TEXT, n_members INT)")
    ct.execute("CREATE TABLE concept(code TEXT, name TEXT, n_members INT)")
    ct.execute("CREATE TABLE broad_index(code TEXT, name TEXT, n_members INT)")
    ct.execute("CREATE TABLE board_member(board_code TEXT, stock TEXT)")
    ct.execute("INSERT INTO board_member VALUES('881129.TI','300308')")
    ct.execute("CREATE TABLE concept_member(concept_code TEXT, stock TEXT)")
    ct.execute("CREATE TABLE broad_index_member(index_code TEXT, stock TEXT)")
    ct.commit()
    ct.close()

    sim_sessions: dict[str, SimContext] = {
        "tm_pit_d2": SimContext(mode="replay", session_id="tm_pit_d2", as_of_date="20261207", as_of_time="10:00:00"),
    }

    class _PitCtx:
        def db_read(self, name: str) -> sqlite3.Connection:
            p = {"news.db": news_db, "amv_board.db": amv_db, "ths_board.db": ths_db}[name]
            c = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
            c.row_factory = sqlite3.Row
            if sim_clock.is_replay():
                sim_clock.apply_sqlite_time_veil(c, name)
            return c

        def panel_json(self, name: str) -> Any:
            if name == "amv_live_sector_track" and sim_clock.is_replay():
                return {"dates": {"20261207": [{"ts": "2026-12-07 10:00:00", "boards": {"881129.TI": {"chg_w": 3.65, "amv_pct": 4.10}}}]}}
            raise FileNotFoundError(name)

        def json_read(self, name: str) -> Any:
            if name == "stock_names":
                return {"names": {"300308": "中际旭创"}}
            raise FileNotFoundError(name)

        class quotes:
            @staticmethod
            def live_snapshot(*_a: Any, **_kw: Any) -> dict[str, Any]:
                return {
                    "trade_date": "20261207", "asof": "2026-12-07 10:00:00", "phase": "intraday",
                    "quotes": {"300308.SZ": {"code": "300308.SZ", "price": 155.0, "last": 155.0, "pct": 4.25, "change_pct": 4.25}},
                }

    pit_ctx = _PitCtx()
    app = FastAPI()

    @app.middleware("http")
    async def _sim_mw(request, call_next):
        sid = request.headers.get("x-sim-session", "")
        with sim_clock.use_sim_context(sim_sessions.get(sid)):
            return await call_next(request)

    app.include_router(news_backend.register(pit_ctx), prefix="/api/p/news")
    app.include_router(sector_backend.register(pit_ctx), prefix="/api/p/sector")
    app.get("/api/p/amv/summary")(lambda: {"trade_date": "2026-12-07", "regime": {"state": "多"}, "position_cap": {"final_pct": 60}})
    app.post("/api/p/sim/universes")(lambda: {"ok": True, "universe": {"uid": "arena_pit_cat", "mode": "live_paper", "cash": 500000.0}})

    panel = _make_asgi_panel_client(app)
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    svc = ArenaService(storage, auth, panel)
    _, tok = auth.create_seat("pit_cat", "防穿越测试猫")
    svc.arena_checkin(tok, skip_tutorial=True)

    # 绑定活跃回放战役 Day-002 08:30（此时连 Day-002 18:40 和 Day-003 19:10 都严禁出现）
    sim_sessions["tm_pit_d2"] = SimContext(mode="replay", session_id="tm_pit_d2", as_of_date="20261207", as_of_time="08:30:00")
    storage.upsert_replay_campaign("pit_cat", {
        "replay_uid": "tm_pit_d2", "agent_id": "pit_cat", "name": "五日防穿越测试",
        "status": "ACTIVE", "blind_mode": False, "blind_spec": None,
        "start_date": "20261204", "trade_date": "20261207", "sim_time": "08:30:00",
        "day_index": 2, "campaign_days": 5,
    })
    storage.mutate_seat("pit_cat", lambda s: s.update(active_replay_uid="tm_pit_d2", replay_uids=["tm_pit_d2"]))

    nb_latest = svc.get_news_brief(tok, limit=10)
    titles_latest = [x["title"] for x in nb_latest["news"]["items"]]
    assert any("早间" in t for t in titles_latest)
    assert not any("剧透" in t or "200亿" in t for t in titles_latest), f"漏出未来新闻: {titles_latest}"

    # 直接验证底层 /api/p/news/latest 在回放态同样已完成第一层服务端截断
    raw_latest = TestClient(app).get("/api/p/news/latest?grades=S,A,B,C", headers={"X-Sim-Session": "tm_pit_d2"}).json()
    assert raw_latest["date"] == "20261207"
    assert not any("剧透" in (r.get("title_show") or "") for r in raw_latest["rows"])

    nb_stock = svc.get_news_brief(tok, ts_code="300308.SZ", limit=10)
    titles_stk = [x["title"] for x in nb_stock["news"]["items"]]
    assert not any("剧透" in t for t in titles_stk), f"按代码查快讯漏出未来新闻: {titles_stk}"

    # 推进至 Day-002 10:00 查 get_sector_leaders -> 无静态主线归档时自动合成实时 mainline_top 且带贡献第一龙头
    sim_sessions["tm_pit_d2"] = SimContext(mode="replay", session_id="tm_pit_d2", as_of_date="20261207", as_of_time="10:00:00")
    storage.upsert_replay_campaign("pit_cat", {
        **storage.get_replay_campaign("pit_cat", "tm_pit_d2"), "sim_time": "10:00:00",
    })
    sec_rep = svc.get_sector_leaders(tok)
    assert len(sec_rep["mainline_top"]) >= 1
    assert sec_rep["mainline_top"][0]["name"] == "通信设备"
    assert sec_rep["mainline_top"][0]["pct"] == 3.65
    assert sec_rep["mainline_top"][0]["leaders"][0]["name"] == "中际旭创"
    assert "未来剧透板块" not in json.dumps(sec_rep, ensure_ascii=False)


def test_compact_token_budget_sector_stale_flag_default_open_names_and_manual_parity(tmp_path: Path) -> None:
    app = FastAPI()
    app.get("/api/p/amv/summary")(lambda: {"trade_date": "2026-12-22", "asof": "2026-12-22 12:30:00", "regime": {"state": "空", "recent_switches": [{"date": "2026-12-01"}] * 10}, "position_cap": {"final_pct": 20, "factors": [{"detail": "x" * 60}] * 4}, "breadth": {"advance": 1200, "decline": 3900}})
    app.get("/api/p/emotion/meta")(lambda: {"ok": True, "asof": "20261222", "score": 25.0, "stage": "冰点", "is_live": True})
    app.get("/api/panic")(lambda: {"ok": True, "asof": "2026-12-22 12:30:00", "value": 22.0, "state": "冰点", "series": [{"date": f"202612{i:02d}", "value": 30.0 + i, "extra": "padding" * 12} for i in range(1, 16)]})
    app.get("/api/p/sector/mainline")(lambda: {"available": True, "asof": "2026-12-18", "sectors": [{"code": "881114.TI", "name": "金属新材料", "grade": "A", "mainline_score": 88.0}]})
    app.get("/api/p/sector/rank")(lambda: {"date": "2026-12-18", "real_pct_live": False, "rows": [{"code": "881114.TI", "name": "金属新材料", "rank": 1, "real_pct": -1.2}, {"code": "881155.TI", "name": "银行", "rank": 5, "real_pct": 1.8}]})
    app.get("/api/p/kline/bars/{ts}")(lambda ts, limit=60: {"code": ts, "bars": [{"date": f"202611{i:02d}", "open": 10.0, "high": 10.5, "low": 9.8, "close": 10.2, "vol": 10000} for i in range(1, int(limit) + 1)]})
    app.get("/api/p/kline/quote5/{ts}")(lambda ts: {"code": ts, "ok": True, "last": 10.2, "pre_close": 10.0, "change_pct": 2.0, "quote_time": "10:30:00", "asks": [{"price": 10.21 + i * 0.01, "vol": 100} for i in range(5)], "bids": [{"price": 10.19 - i * 0.01, "vol": 100} for i in range(5)], "ticks": [{"t": "10:29:59", "p": 10.2, "v": 50}] * 30})
    app.get("/api/p/kline/volume_profile/{ts}")(lambda ts: {"asof": "2026-12-22", "total_v": 50000, "buckets": list(range(40))})
    app.get("/api/f10_brief/{ts}")(lambda ts: {"code": ts, "pe_ttm": 15.0, "pb_mrq": 1.8, "sector": "能源", "gd_plans": [{"who": "某股东", "detail": "很长的减持详情" * 30}] * 8})
    app.get("/api/p/news/list")(lambda: {"ok": True, "rows": [{"uid": f"n{i}", "source_ts": 100 + i, "trade_date": "20261222", "time": "10:00", "title_show": "测试快讯" * 8} for i in range(8)]})
    app.post("/api/p/sim/universes")(lambda: {"ok": True, "universe": {"uid": "arena_slim", "mode": "live_paper", "cash": 500000.0}})

    panel = _make_asgi_panel_client(app)
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    svc = ArenaService(storage, auth, panel)
    _, tok = auth.create_seat("slim_cat", "省流猫")
    svc.arena_checkin(tok, skip_tutorial=True)

    # 1) compact=True 显著降低 get_market_overview 与 get_stock_brief 返回体积
    ov_full = svc.get_market_overview(tok, compact=False)
    ov_comp = svc.get_market_overview(tok, compact=True)
    assert estimate_tokens(ov_comp) < estimate_tokens(ov_full) * 0.45
    assert "panic" not in ov_comp and ov_comp["latest"]["amv_regime"] == "空"

    sb_full = svc.get_stock_brief(tok, ts_code="600256.SH", daily_limit=60, compact=False, include_news=True)
    sb_comp = svc.get_stock_brief(tok, ts_code="600256.SH", compact=True)
    sb_sec = svc.get_stock_brief(tok, ts_code="600256.SH", sections=["quote"])
    assert estimate_tokens(sb_comp) < estimate_tokens(sb_full) * 0.45
    assert "chips" not in sb_comp and "gd_plans" not in sb_comp["f10"]
    assert "quote" in sb_sec and "f10" not in sb_sec and "daily_bars" not in sb_sec

    # 2) get_sector_leaders 在静态库落后（12-18 < 12-22）且无实时叠加时显式标记 stale=True，并提供 intraday_pct_top
    sec_doc = svc.get_sector_leaders(tok)
    assert sec_doc["latest"]["stale"] is True
    assert sec_doc["latest"]["solidified_asof"] == "2026-12-18"
    assert sec_doc["intraday_pct_top"][0]["name"] == "银行"

    # 3) 默认不遮挡股票名称：前后端战役模型默认 blind_mode 均为 False
    assert aa_plugin_backend.CampaignPromptBody().blind_mode is False
    assert aa_plugin_backend.BatchCampaignPromptBody().blind_mode is False
    import inspect
    assert inspect.signature(aa_companion.enqueue_campaign_wake).parameters["blind_mode"].default is False

    # 4) 撤单契约对齐：工具表、手册 cancel_and_tif、靶场 drill_cancel、SDK ArenaClient.cancel_order
    assert "cancel_order" in ALL_TOOL_NAMES
    man_cancel = svc.get_arena_manual(tok, topic="cancel_and_tif")
    assert man_cancel["ok"] is True and "cancel_order" in man_cancel["content"]
    man_sdk = svc.get_arena_manual(tok, topic="python_sdk")
    assert "def cancel_order(" in man_sdk["content"]

    d1 = svc.arena_onboard(tok, action="drill_cancel")
    assert d1["passed"] is False and d1["error_code"] == "pending_order_staged"
    d2 = svc.arena_onboard(tok, action="drill_cancel", order_id="tutorial_ord_1")
    assert d2["passed"] is True and "pending_orders_count=0" in d2["lesson"]
