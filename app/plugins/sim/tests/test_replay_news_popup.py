# -*- coding: utf-8 -*-
"""全景模拟快讯实时弹窗、因果截断、S 级急停与事件时间轴因果防剧透隔离单测（零 create_app）。"""
from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
import sqlite3
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.core import contract, paths as _paths, sim_clock
from app.plugins.event import backend as event_backend
from app.plugins.news import backend as news_backend
from app.plugins.sim import replay, replay_news
from app.plugins.sim._helpers import TZ_SH as _TZ_SH
from app.plugins.sim.market_data import SimMarketData
from app.plugins.sim.store import SimStore


def _ts(h: int, m: int, s: int = 0, d8: str = "20250122") -> int:
    dt = _dt.datetime.strptime(f"{d8} {h:02d}:{m:02d}:{s:02d}", "%Y%m%d %H:%M:%S").replace(tzinfo=_TZ_SH)
    return int(dt.timestamp())


def _build_news_and_sim_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    pyarrow = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")

    tp_db = tmp_path / "track_pool.db"
    c_tp = sqlite3.connect(tp_db)
    c_tp.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL, amount REAL)")
    c_tp.execute("CREATE TABLE factor (ts_code TEXT, trade_date TEXT, factor REAL)")
    c_tp.execute("CREATE TABLE sentiment (trade_date TEXT, ts TEXT, stage TEXT, zt_total INT, dt_total INT, height INT, up_cnt INT, down_cnt INT)")
    for d8, cl in (("20250121", 100.0), ("20250122", 102.0)):
        c_tp.execute("INSERT INTO kline VALUES ('000858.SZ', ?, 100.0, 103.0, 99.5, ?, 500000, 50000000)", (d8, cl))
        c_tp.execute("INSERT INTO kline VALUES ('600036.SH', ?, 40.0, 41.0, 39.5, 40.5, 400000, 16000000)", (d8,))
        c_tp.execute("INSERT INTO factor VALUES ('000858.SZ', ?, 1.0)", (d8,))
        c_tp.execute("INSERT INTO factor VALUES ('600036.SH', ?, 1.0)", (d8,))
        c_tp.execute("INSERT INTO sentiment VALUES (?, 'close', '发酵', 55, 5, 4, 3200, 1600)", (d8,))
    c_tp.commit()
    c_tp.close()

    amv_db = tmp_path / "amv_board.db"
    c_amv = sqlite3.connect(amv_db)
    c_amv.execute("CREATE TABLE daily_total (date TEXT, total REAL, ma10 REAL)")
    c_amv.execute("CREATE TABLE sector_daily (date TEXT, level TEXT, code TEXT, name TEXT, amv REAL, share REAL, rank INT, chg1 REAL, chg5 REAL, bias10 REAL)")
    c_amv.execute("CREATE TABLE stock_top (date TEXT, board_code TEXT, stock_code TEXT, stock_name TEXT, amv REAL, amt REAL, rank INT)")
    c_amv.execute("CREATE TABLE stock_state (code TEXT, date TEXT, alive REAL, sh REAL)")
    c_amv.execute("INSERT INTO daily_total VALUES ('2025-01-21', 5000.0, 4800.0)")
    c_amv.execute("INSERT INTO stock_top VALUES ('2025-01-21','881121.TI','000858','五粮液',5e9,0.02,1)")
    c_amv.commit()
    c_amv.close()

    news_db = tmp_path / "news.db"
    c_news = sqlite3.connect(news_db)
    c_news.executescript(
        """
        CREATE TABLE news_raw (
            uid TEXT PRIMARY KEY, source TEXT, source_ts INTEGER, trade_date TEXT,
            title TEXT, content TEXT, url TEXT, stock_codes TEXT, stock_names TEXT,
            stocks_json TEXT, source_level TEXT, parse_warn TEXT, fetched_at TEXT
        );
        CREATE TABLE news_tag (uid TEXT PRIMARY KEY, usability TEXT);
        CREATE TABLE news_group (group_id TEXT PRIMARY KEY, first_source_ts INTEGER, member_count INTEGER);
        CREATE TABLE news_group_member (group_id TEXT, uid TEXT);
        CREATE TABLE source_state (source TEXT, status TEXT, status_reason TEXT, last_success_at TEXT, last_nonempty_at TEXT, last_error TEXT);
        """
    )
    # 08:20 早盘基线 S 级（启动战役 08:30 时应记入已读基线，首次步进不洪峰轰炸）
    c_news.execute(
        "INSERT INTO news_raw VALUES ('cls:pre','cls',?,'20250122','央行盘前发布流动性公告','央行盘前发布流动性公告','','','','','A','','2025-01-22 08:20:05')",
        (_ts(8, 20),),
    )
    c_news.execute("INSERT INTO news_tag VALUES ('cls:pre','U2')")

    # 10:00 单源突发（含 shock 词「制裁」+ U2，无股票代码）：上午单源应为 A 级，下午 14:00 东财跨源转载后才升为 S 级（event_multi）
    c_news.execute(
        "INSERT INTO news_raw VALUES ('cls:1000','cls',?,'20250122','海外突发半导体设备出口制裁升级','海外突发半导体设备出口制裁升级，产业链紧急评估。','','','','','','','2025-01-22 10:00:05')",
        (_ts(10, 0),),
    )
    c_news.execute("INSERT INTO news_tag VALUES ('cls:1000','U2')")
    c_news.execute(
        "INSERT INTO news_raw VALUES ('cls:1002','cls',?,'20250122','海外突发半导体设备出口制裁升级','海外突发半导体设备出口制裁升级，产业链紧急评估跟进。','','','','','','','2025-01-22 10:02:05')",
        (_ts(10, 2),),
    )
    c_news.execute("INSERT INTO news_tag VALUES ('cls:1002','U2')")
    c_news.execute(
        "INSERT INTO news_raw VALUES ('em:1400','em',?,'20250122','海外突发半导体设备出口制裁升级','海外突发半导体设备出口制裁升级，多部门回应。','','','','','','','2025-01-22 14:00:05')",
        (_ts(14, 0),),
    )
    c_news.execute("INSERT INTO news_tag VALUES ('em:1400','U2')")
    # 模拟离线 news_group 早已把上午和下午归入同一组（检验回放时绝不能把下午的东财信源提前算进上午 10:05 的 group_sources！）
    c_news.execute("INSERT INTO news_group VALUES ('grp_sanction', ?, 3)", (_ts(10, 0),))
    for u in ("cls:1000", "cls:1002", "em:1400"):
        c_news.execute("INSERT INTO news_group_member VALUES ('grp_sanction', ?)", (u,))

    # 10:03 全市场 S 级必看（非自选股 600036 招商银行 + CLS A 级电报）
    c_news.execute(
        "INSERT INTO news_raw VALUES ('cls:1003','cls',?,'20250122','央行宣布下调存款准备金率0.5个百分点','央行宣布下调存款准备金率0.5个百分点，招商银行等受益。','','600036','招商银行','','A','','2025-01-22 10:03:10')",
        (_ts(10, 3, 10),),
    )
    c_news.execute("INSERT INTO news_tag VALUES ('cls:1003','U1')")

    # 10:06 命中回放自选股 000858 五粮液 的 U1 实质催化 -> mine=True 升为 S 级（focus_catalyst:U1）
    c_news.execute(
        "INSERT INTO news_raw VALUES ('cls:1006','cls',?,'20250122','五粮液披露百亿特别分红实施方案','五粮液(000858)公告披露百亿特别分红实施方案。','','000858','五粮液','','','','2025-01-22 10:06:08')",
        (_ts(10, 6, 8),),
    )
    c_news.execute("INSERT INTO news_tag VALUES ('cls:1006','U1')")
    c_news.commit()
    c_news.close()

    d5m, d1m, rdir = tmp_path / "tdx_5m", tmp_path / "tdx_1m", tmp_path / "daily_review"
    d5m.mkdir()
    d1m.mkdir()
    rdir.mkdir()
    t5 = pyarrow.table({
        "trade_date": pyarrow.array([20250122, 20250122, 20250122], type=pyarrow.int32()),
        "hhmm": pyarrow.array([935, 1030, 1500], type=pyarrow.int32()),
        "open": pyarrow.array([100.5, 101.0, 101.5], type=pyarrow.float32()),
        "high": pyarrow.array([101.2, 101.6, 102.0], type=pyarrow.float32()),
        "low": pyarrow.array([100.2, 100.8, 101.2], type=pyarrow.float32()),
        "close": pyarrow.array([101.0, 101.4, 101.8], type=pyarrow.float32()),
        "vol_lots": pyarrow.array([3000.0, 3200.0, 3500.0], type=pyarrow.float32()),
        "amount": pyarrow.array([3e7, 3.2e7, 3.5e7], type=pyarrow.float32()),
    })
    pq.write_table(t5, d5m / "000858.parquet")

    pdir = tmp_path / "panel_json"
    pdir.mkdir()
    # 实盘 focus_levels 故意放 600036（与回放沙箱 000858 不同，验证沙箱关注池 100% 隔离）
    live_focus = {"items": [{"code": "600036.SH", "name": "招商银行"}]}
    (pdir / "focus_levels.json").write_text(json.dumps(live_focus, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(_paths, "READABLE_PANEL", {"focus_levels": pdir / "focus_levels.json"})

    dbs = {"track_pool.db": tp_db, "amv_board.db": amv_db, "news.db": news_db}

    class _Ctx:
        id = "sim_news_test"
        data_dir = tmp_path / "sim_out"
        db_path = str(news_db)

        def register_hook(self, name: str, fn: Any) -> None:
            contract.register_hook(name, fn)

        def db_read(self, name: str) -> sqlite3.Connection:
            conn = sqlite3.connect(f"file:{dbs[name].as_posix()}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            sim_clock.apply_sqlite_time_veil(conn, name)
            return conn

        def parquet_dir(self, name: str) -> Path:
            return d5m if name == "tdx_5m" else d1m

        def text_dir(self, name: str) -> Path:
            return rdir

        def panel_json(self, name: str) -> dict[str, Any]:
            if sim_clock.is_replay() and callable(h := contract.get_hook("sim.panel_json")):
                if (res := h(name, sim_clock.get_sim_context())) is not None:
                    return res
            return json.loads((pdir / f"{name}.json").read_text(encoding="utf-8"))

        def json_read(self, name: str) -> dict[str, Any]:
            return {"names": {"000858": "五粮液", "600036": "招商银行"}, "etfs": {}}

    ctx = _Ctx()
    ctx.data_dir.mkdir(parents=True, exist_ok=True)
    return ctx, SimStore(ctx=ctx), SimMarketData(ctx=ctx)


@pytest.fixture(autouse=True)
def _restore_hooks_and_sim_ctx():
    saved_hooks = dict(contract._HOOKS)  # noqa: SLF001
    tok = sim_clock.set_sim_context(sim_clock.LIVE_CONTEXT)
    replay_news.clear_replay_news_session()
    try:
        yield
    finally:
        replay_news.clear_replay_news_session()
        sim_clock.reset_sim_context(tok)
        contract._HOOKS.clear()  # noqa: SLF001
        contract._HOOKS.update(saved_hooks)  # noqa: SLF001


def test_causal_zero_future_leak_and_ssot_parity_and_sandbox_focus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, store, md = _build_news_and_sim_env(tmp_path, monkeypatch)
    replay.register_sim_hooks(ctx, store, md)
    app = FastAPI()
    app.include_router(news_backend.register(ctx), prefix="/api/p/news")
    client = TestClient(app)

    sess, _ = replay.start_campaign(store, md, start_date="20250122", watchlist=["000858.SZ"])
    uid = sess["session_id"]

    # 1. 上午 10:01 截断：下午 14:00 的东财跨源转载绝不能把上午单源快讯提前抬成 group_sources=2 / S 级
    hook = contract.get_hook("news.replay_delta")
    assert callable(hook)
    delta_1001 = hook(date8="20250122", prev_ts=_ts(9, 55), curr_ts=_ts(10, 1), focus_codes={"000858"})
    hit_1001 = next(r for r in delta_1001 if r["uid"] == "cls:1000")
    assert hit_1001["group_sources"] == 1
    assert hit_1001["grade"] == "A", f"下午跨源转载提前泄露导致上午误升 S 级: {hit_1001}"
    assert hit_1001["major"] == 0

    # 2. SSOT 一致性 + 沙箱关注池隔离（实盘 focus=600036 不得污染回放 focus=000858）
    sc_1007 = sim_clock.SimContext(mode="replay", session_id=uid, as_of_date="20250122", as_of_time="10:07:00")
    with sim_clock.use_sim_context(sc_1007):
        list_rows = client.get("/api/p/news/list?view=all&date=20250122").json()["rows"]
    delta_all = {r["uid"]: r for r in hook(date8="20250122", prev_ts=0, curr_ts=_ts(10, 7), focus_codes={"000858"})}
    by_uid = {r["uid"]: r for r in list_rows}
    assert by_uid["cls:1006"]["mine"] is True and by_uid["cls:1006"]["grade"] == "S"
    assert by_uid["cls:1003"]["mine"] is False, "实盘 focus_levels(600036) 不得串入回放态 mine 判定"
    for check_uid in ("cls:1000", "cls:1003", "cls:1006"):
        assert by_uid[check_uid]["grade"] == delta_all[check_uid]["grade"]
        assert by_uid[check_uid]["major"] == delta_all[check_uid]["major"]
        assert by_uid[check_uid]["mine"] == delta_all[check_uid]["mine"]
        assert by_uid[check_uid]["merged_count"] == delta_all[check_uid]["merged_count"]


def test_dedup_upgrade_reemit_s_auto_pause_and_pluggable_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, store, md = _build_news_and_sim_env(tmp_path, monkeypatch)
    replay.register_sim_hooks(ctx, store, md)
    news_backend.register(ctx)

    sess, _ = replay.start_campaign(store, md, start_date="20250122", watchlist=["000858.SZ"])
    uid = sess["session_id"]

    # 1. 首步 08:30 -> 09:30：08:20 早盘快讯作为已读基线不触发弹窗洪峰
    s0 = replay.step_campaign(store, md, session_id=uid, target_time="09:30:00", news_popup_mode="sa", news_auto_pause="off")
    assert s0["triggered_news"] == []

    # 2. 09:30 -> 10:01（sa 模式）：10:00 A 级单源快讯首次弹出
    s1 = replay.step_campaign(store, md, session_id=uid, target_time="10:01:00", ignore_breakpoints=True, news_popup_mode="sa", news_auto_pause="off")
    assert [r["uid"] for r in s1["triggered_news"]] == ["cls:1000"]
    assert s1["triggered_news"][0]["grade"] == "A" and s1["triggered_news"][0]["upgraded"] is False

    # 3. 10:01 -> 10:02：同簇新增同级跟进 cls:1002，不重复弹窗
    s2 = replay.step_campaign(store, md, session_id=uid, minutes=1, ignore_breakpoints=True, news_popup_mode="sa", news_auto_pause="off")
    assert s2["triggered_news"] == []

    # 4. S 级自动暂停精确截断：从 10:02 步进 +10m（计划 10:12），开启 all_s 应在 10:03 精确急停，绝不提前泄露 10:06 快讯！
    s3 = replay.step_campaign(store, md, session_id=uid, minutes=10, ignore_breakpoints=True, news_popup_mode="sa", news_auto_pause="all_s")
    assert s3["news_auto_paused"] is True
    assert s3["session"]["as_of_time"] == "10:03:00"
    assert [r["uid"] for r in s3["triggered_news"]] == ["cls:1003"]

    # 5. 默认 mine_s 自动暂停：从 10:03 步进 +10m，命中 10:06 我的票（000858）S 级催化精确停在 10:06:00
    s4 = replay.step_campaign(store, md, session_id=uid, minutes=10, ignore_breakpoints=True, news_popup_mode="mine_s_plus", news_auto_pause="mine_s")
    assert s4["news_auto_paused"] is True
    assert s4["session"]["as_of_time"] == "10:06:00"
    assert [r["uid"] for r in s4["triggered_news"]] == ["cls:1006"]

    # 6. 下午 14:00 东财跨源确认使 cls:1000 由 A 升 S（event_multi）-> 允许补弹一次且标 upgraded=True
    s5 = replay.step_campaign(store, md, session_id=uid, target_time="14:05:00", ignore_breakpoints=True, news_popup_mode="sa", news_auto_pause="off")
    up_hit = next((r for r in s5["triggered_news"] if r["uid"] == "cls:1000"), None)
    assert up_hit is not None and up_hit["grade"] == "S" and up_hit["upgraded"] is True

    # 7. 可插拔降级：卸载 news.replay_delta 钩子后步进零报错、返回空列表
    contract._HOOKS.pop("news.replay_delta", None)  # noqa: SLF001
    s6 = replay.step_campaign(store, md, session_id=uid, minutes=5, ignore_breakpoints=True, news_popup_mode="sa", news_auto_pause="all_s")
    assert s6["triggered_news"] == [] and s6["news_auto_paused"] is False


def test_event_timeline_replay_clickable_causal_mask_and_reveal_restore(tmp_path: Path) -> None:
    ledger_dir = tmp_path / "event_ledger"
    ledger_dir.mkdir()
    (ledger_dir / "ev_semi.json").write_text(
        json.dumps(
            {
                "id": "ev_semi", "名称": "算力芯片国产替代", "主题": "半导体",
                "状态": "已落地", "起始日": "2025-01-10", "最近进展日": "2025-02-15",
                "一句话结论": "二月政策全面落地后板块兑现见顶。",
                "关联标的": [{"code": "000858", "name": "五粮液", "角色": "观测"}],
                "节点": [
                    {"date": "2025-01-10", "类型": "政策", "标题": "一月立项启动", "事实": "立项", "影响": "催化", "来源": "公告"},
                    {"date": "2025-02-15", "类型": "盘面", "标题": "二月利好兑现", "事实": "兑现", "影响": "见顶", "来源": "复盘"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    class _EvCtx:
        def text_dir(self, name: str) -> Path:
            assert name == "event_ledger"
            return ledger_dir

    app = FastAPI()
    app.include_router(event_backend.register(_EvCtx()), prefix="/api/p/event")
    client = TestClient(app)

    # 回放未揭晓（reveal=False）：允许查看截至 2025-01-22 的历史节点，不泄露未来节点、事后「已落地」状态与事后结论
    with sim_clock.use_sim_context(sim_clock.SimContext(mode="replay", session_id="s1", as_of_date="20250122", as_of_time="10:30:00", reveal=False)):
        d_unrev = client.get("/api/p/event/data").json()
    assert d_unrev["replay"] is True and d_unrev["revealed"] is False and d_unrev["count"] == 1
    ev_u = d_unrev["events"][0]
    assert ev_u["causal_masked"] is True
    assert ev_u["status"] == "待观察"
    assert ev_u["conclusion"] == ""
    assert [n["date"] for n in ev_u["nodes"]] == ["2025-01-10"]

    # 破壁揭晓后（reveal=True）：恢复真实状态与一句话结论（节点仍按回放日锚定）
    with sim_clock.use_sim_context(sim_clock.SimContext(mode="replay", session_id="s1", as_of_date="20250122", as_of_time="15:00:00", reveal=True)):
        d_rev = client.get("/api/p/event/data").json()
    assert d_rev["replay"] is True and d_rev["revealed"] is True
    ev_r = d_rev["events"][0]
    assert ev_r["causal_masked"] is False
    assert ev_r["status"] == "已落地"
    assert "全面落地" in ev_r["conclusion"]
