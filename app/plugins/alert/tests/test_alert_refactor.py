# -*- coding: utf-8 -*-
"""预警页重构专项单测：自选分组联动降噪、回放隔离、系统通栏与设定时间缺失兜底、排序持久化。"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from app.core import paths as core_paths
from app.core import sim_clock
from app.core.contract import PluginContext, load_manifest
from app.plugins.alert import backend as B
from app.plugins.alert import views as V

PLUGIN_DIR = Path(__file__).resolve().parents[1]


def _ep(router, path: str, method: str = "GET"):
    for r in router.routes:
        if getattr(r, "path", None) == path and method in getattr(r, "methods", set()):
            return r.endpoint
    raise AssertionError(f"missing route {method} {path}")


@pytest.fixture()
def alert_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    store = tmp_path / "alert_plan_persistent.json"
    flow = tmp_path / "alert_flow.jsonl"
    quotes = tmp_path / "watchlist_quotes.json"
    todo = tmp_path / "alert_todo.json"
    watchlist = tmp_path / "watchlist.json"
    bp = tmp_path / "battle_plan.json"

    quotes.write_text(json.dumps({"quotes": {
        "603728.SH": {"price": 50.0},
        "002368.SZ": {"price": 24.0},
    }}), encoding="utf-8")
    bp.write_text(json.dumps({"operations": [], "watch_levels": []}), encoding="utf-8")
    watchlist.write_text(json.dumps({
        "groups": [
            {"id": "stock_default", "name": "自选", "kind": "stock", "order": 1},
            {"id": "g_trend", "name": "趋势", "kind": "stock", "order": 2},
            {"id": "g_track", "name": "追踪", "kind": "stock", "order": 3},
            {"id": "sector_default", "name": "板块", "kind": "sector", "order": 8},
        ],
        "items": [
            {"kind": "stock", "code": "603728.SH", "name": "鸣志电器", "group": "g_trend", "groups": ["g_trend"]},
            {"kind": "stock", "code": "002368", "name": "太极股份", "group": "g_track", "groups": ["g_trend", "g_track"]},
            {"kind": "stock", "code": "600519.SH", "name": "贵州茅台", "group": "stock_default", "groups": ["stock_default"]},
            {"kind": "sector", "code": "881145.TI", "name": "电力", "group": "sector_default", "groups": ["sector_default"]},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    todo.write_text(json.dumps({
        "updated_at": "2026-12-20 10:15:00",
        "phase": "INTRADAY",
        "mode": "live",
        "alerts": [
            {"level": "danger", "message": "鸣志电器 -5.85%（大跌）", "ts": "2026-12-20 10:12:00", "source": "pool-move", "ts_code": "603728"},
            {"level": "danger", "message": "路人甲股 -6.10%（全市场噪音）", "ts": "2026-12-20 10:12:01", "source": "pool-move", "ts_code": "000999.SZ"},
            {"level": "warn", "message": "另有 44 只处于防线下方", "ts": "2026-12-20 10:12:02", "source": "defense", "ts_code": None},
        ],
        "todos": [
            {"id": "TD-1", "text": "太极股份 跌破黄线——待裁决", "ts_code": "002368.SZ", "source": "defense", "ts": "2026-12-20 10:13:00", "status": "OPEN"},
            {"id": "TD-2", "text": "已关闭待办不展示", "ts_code": "603728.SH", "source": "defense", "ts": "2026-12-20 10:13:00", "status": "DONE"},
            {"id": "TD-3", "text": "贵州茅台 回踩白线", "ts_code": "600519.SH", "source": "defense", "ts": "2026-12-20 10:14:00", "status": "OPEN"},
        ],
    }, ensure_ascii=False), encoding="utf-8")

    monkeypatch.setitem(core_paths.WRITABLE_PANEL, "alert_plan", store)
    monkeypatch.setitem(core_paths.WRITABLE_JSONL, "alert_flow", flow)
    monkeypatch.setattr(core_paths, "OUT_DIR", tmp_path / "out")
    monkeypatch.setattr(B.STORE, "STORE_FILE", str(store))
    monkeypatch.setattr(B.STORE, "FLOW_FILE", str(flow))
    monkeypatch.setattr(B, "QUOTES", str(quotes))
    monkeypatch.setattr(B, "FOCUS", str(tmp_path / "focus_levels.json"))
    monkeypatch.setattr(B, "INTRADAY", str(tmp_path / "intraday.json"))
    monkeypatch.setattr(B, "ALERT_TODO", str(todo))
    monkeypatch.setattr(B, "WATCHLIST", str(watchlist))
    monkeypatch.setattr(B, "PERSISTENT", str(store))
    monkeypatch.setattr(B.AA, "BP_FILE", str(bp))
    ctx = PluginContext(load_manifest(PLUGIN_DIR))
    router = B.register(ctx)
    return {
        "ctx": ctx,
        "store": store,
        "list": _ep(router, "/alert/list", "GET"),
        "write": _ep(router, "/alert/write", "POST"),
    }


def test_todo_watchlist_groups_default_empty_filter_and_replay_isolation(alert_env) -> None:
    list_fn, write_fn = alert_env["list"], alert_env["write"]

    # 1) 默认未勾选任何自选分组：零噪音（alerts / todos 为空），但返回股票分组供勾选（不含 sector 组）
    d0 = list_fn()
    td0 = d0["todo"]
    assert [g["id"] for g in td0["groups"]] == ["stock_default", "g_trend", "g_track"]
    assert td0["selected_group_ids"] == []
    assert td0["alerts"] == [] and td0["todos"] == []
    assert td0["raw_alert_count"] == 3 and td0["raw_todo_count"] == 2

    # 2) 勾选 g_trend（含 603728.SH 与跨组 002368.SZ）：持久化保存并仅过滤命中所选分组的异动，剔除无代码汇总噪音与非所选组
    r_save = write_fn({"action": "set_todo_groups", "group_ids": ["g_trend"]})
    assert r_save["ok"] is True and r_save["todo_group_ids"] == ["g_trend"]

    d1 = list_fn()
    td1 = d1["todo"]
    assert td1["selected_group_ids"] == ["g_trend"]
    assert [a["code"] for a in td1["alerts"]] == ["603728.SH"]
    assert td1["alerts"][0]["matched_groups"] == ["趋势"]
    assert td1["alerts"][0]["event_id"]
    assert [t["code"] for t in td1["todos"]] == ["002368.SZ"]
    assert td1["todos"][0]["id"] == "TD-1"

    # 3) 多选 g_trend + stock_default：合并命中且自动去重
    assert write_fn({"action": "set_todo_groups", "group_ids": ["g_trend", "stock_default", "g_trend"]})["todo_group_ids"] == ["g_trend", "stock_default"]
    d2 = list_fn()
    assert {t["code"] for t in d2["todo"]["todos"]} == {"002368.SZ", "600519.SH"}

    # 4) 回放态 sim_sealed 严格隔离实盘异动与分组（即使实盘已保存 todo_group_ids）
    sc = sim_clock.SimContext(mode="replay", session_id="s_todo_iso", as_of_date="20261211", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sc):
        dr = list_fn()
        assert dr["sim_replay"] is True
        assert dr["todo"]["sim_sealed"] is True
        assert dr["todo"]["alerts"] == [] and dr["todo"]["todos"] == []
        assert dr["todo"]["groups"] == [] and dr["todo"]["selected_group_ids"] == []


def test_card_sort_persistence_system_group_and_missing_created_at_fallback(alert_env) -> None:
    list_fn, write_fn = alert_env["list"], alert_env["write"]

    # 默认 urgency，未显式写入时 card_sort_saved=False
    d0 = list_fn()
    assert d0["card_sort"] == "urgency" and d0["card_sort_saved"] is False

    # 非法排序枚举拒绝
    bad = write_fn({"action": "set_card_sort", "sort": "random_mode"})
    assert bad["ok"] is False and "sort" in bad["error"]

    # 切换并持久化 created_asc / created_desc
    ok_asc = write_fn({"action": "set_card_sort", "sort": "created_asc"})
    assert ok_asc["ok"] is True and ok_asc["card_sort"] == "created_asc"
    d1 = list_fn()
    assert d1["card_sort"] == "created_asc" and d1["card_sort_saved"] is True

    # 系统级 L1 与个股 L2 分组元数据 + created_at 缺失时不伪造 0 天
    assert write_fn({"action": "add", "type": "INDEX_PCT_BELOW", "value": 2.0})["ok"] is True
    assert write_fn({"action": "add", "type": "PRICE_BELOW", "code": "603728.SH", "name": "鸣志电器", "value": 46.0})["ok"] is True
    d2 = list_fn()
    sys_grp = next(g for g in d2["groups"] if g["key"] == "__system__")
    stk_grp = next(g for g in d2["groups"] if g["key"] == "603728.SH")
    assert sys_grp["is_system"] is True and sys_grp["exit"] == "L1"
    assert stk_grp["is_system"] is False and stk_grp["oldest_created_at"]

    # 视图层缺失 created_at 安全返回 days_elapsed=None，绝不编造日期
    ref = dt.date(2026, 12, 20)
    legacy_desc = V._describe({
        "dp_id": "AL-LEGACY-600000.SH-10",
        "theme": "浦发银行 跌破 10 提醒",
        "exit": "L2",
        "state": "MONITORING",
        "enabled": True,
        "condition": {"terms": [{"metric": "stock_price", "code": "600000.SH", "op": "<", "value": 10.0}]},
    }, {}, today=ref)
    assert legacy_desc["created_at"] is None
    assert legacy_desc["days_elapsed"] is None

    known_desc = V._describe({
        "dp_id": "AL-KNOWN-600000.SH-10",
        "theme": "浦发银行 跌破 10 提醒",
        "exit": "L2",
        "state": "MONITORING",
        "enabled": True,
        "created_at": "2026-11-05 09:35:00",
        "condition": {"terms": [{"metric": "stock_price", "code": "600000.SH", "op": "<", "value": 10.0}]},
    }, {}, today=ref)
    assert known_desc["days_elapsed"] == 45
