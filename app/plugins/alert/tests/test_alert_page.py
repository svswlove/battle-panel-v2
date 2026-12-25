# -*- coding: utf-8 -*-
"""预警页 8810 API（2026-11-07 预警页重建任务书 §二/§六）。

跑法：cd projects/panel-v2 && python -m pytest app/tests/test_alert_page.py -q
边界：临时存储 + 假 ctx，不读写生产 data/panel、不发推送。

守的规则：
  · 写只走 alert_store（唯一写入口）；条目结构只由 add_alert 生成
  · 只提醒不下单：插件不得 import 下单链
  · 出口互斥：系统级类型只能 L1，个股级只能 L2
  · 手工开关只改 enabled 通道（→ CLOSED），不删记录
"""
import ast
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.core import paths as core_paths  # noqa: E402
from app.core.contract import PluginContext, load_manifest  # noqa: E402
from app.plugins.alert import backend as B  # noqa: E402

PLUGIN_DIR = Path(ROOT) / "app" / "plugins" / "alert"
_SENTINEL = object()


def _endpoint(path, method="POST", ctx=_SENTINEL):
    use_ctx = PluginContext(load_manifest(PLUGIN_DIR)) if ctx is _SENTINEL else ctx
    router = B.register(use_ctx)
    for r in router.routes:
        if getattr(r, "path", None) == path and method in getattr(r, "methods", set()):
            return r.endpoint
    raise AssertionError("路由不存在：%s %s" % (method, path))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    store = tmp_path / "alert_plan_persistent.json"
    flow = tmp_path / "alert_flow.jsonl"
    quotes = tmp_path / "watchlist_quotes.json"
    quotes.write_text(json.dumps({"quotes": {"600271.SH": {"price": 7.27}}}), encoding="utf-8")
    monkeypatch.setitem(core_paths.WRITABLE_PANEL, "alert_plan", store)
    monkeypatch.setitem(core_paths.WRITABLE_JSONL, "alert_flow", flow)
    monkeypatch.setattr(core_paths, "OUT_DIR", tmp_path / "out")
    monkeypatch.setattr(B.STORE, "STORE_FILE", str(store))
    monkeypatch.setattr(B.STORE, "FLOW_FILE", str(flow))
    monkeypatch.setattr(B, "QUOTES", str(quotes))
    monkeypatch.setattr(B, "FOCUS", str(tmp_path / "focus_levels.json"))
    monkeypatch.setattr(B, "INTRADAY", str(tmp_path / "intraday.json"))
    monkeypatch.setattr(B, "ALERT_TODO", str(tmp_path / "alert_todo.json"))
    monkeypatch.setattr(B, "PERSISTENT", str(store))
    monkeypatch.setattr(B.AA, "BP_FILE", str(tmp_path / "battle_plan.json"))
    (tmp_path / "battle_plan.json").write_text(json.dumps({"operations": [], "watch_levels": []}),
                                               encoding="utf-8")
    return {"dir": tmp_path, "store": store, "flow": flow}


def _doc(env):
    if not env["store"].exists():
        return {"plans": []}
    return json.loads(env["store"].read_text(encoding="utf-8"))


def test_add_price_alert_writes_v2_entry(env):
    r = _endpoint("/alert/write")({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH",
                                  "name": "航天信息", "value": 7.0, "source": "kline"})
    assert r["ok"] and r["added"] is True
    e = _doc(env)["plans"][0]
    assert e["exit"] == "L2" and e["source"] == "kline" and e["state"] == "PENDING"
    assert e["enabled"] is True and e["condition"]["terms"][0]["value"] == 7.0
    assert e["severity"] == "notify"


def test_list_shape_has_enums_and_flow(env):
    _endpoint("/alert/write")({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH", "value": 7.0})
    d = _endpoint("/alert/list", "GET")()
    assert d["ok"] and d["plans"] and d["plans"][0]["kind_cn"] == "跌破价"
    assert {x["code"] for x in d["enums"]["states"]} >= {"PENDING", "MONITORING", "PUSHED", "CLOSED"}
    assert {x["code"] for x in d["enums"]["exits"]} == {"L1", "L2"}
    assert len(d["enums"]["types"]) >= 10
    assert d["flow"] and d["flow"][0]["to"] == "PENDING"
    assert "todo" in d and "notify" in d
    # 卡片分组（2026-11-07 主人要的卡片式）：一只票一张卡 + 徽标文案 + 亮灭位
    assert d["groups"] and d["groups"][0]["code"] == "600271.SH"
    p = d["plans"][0]
    assert p["lit"] is True and p["name"] == "600271.SH"
    # 徽标 = 防线名 + 距离（2026-11-07 01:5x 主人：不要显示阀值数字）
    assert p["level_tag"] == "价位"          # 查不到同价防守线 → 叫「价位」
    assert p["badge"].startswith("价位")
    if "%" in p["badge"]:
        assert "+3.9%" in p["badge"]        # 7.27 vs 7.00 → +3.9%
        # 靠近防线：5% 内给外圈深浅（prox 0~1），1% 内 hot（主人 2026-11-07）
        assert 0 < p["prox"] < 1, "5% 内应该给外圈深浅"
        assert p["hot"] is False, "3.9% 还不是红线"
    assert "7.0" not in p["badge"], "徽标不得外露阀值数字"


def test_group_freeze_and_unfreeze(env):
    """整卡冻结：一只票的所有防线一次全关 → 卡片 frozen；恢复后回到 PENDING。"""
    w = _endpoint("/alert/write")
    for v in (7.0, 6.8):
        w({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH", "value": v})
    assert w({"action": "toggle_group", "code": "600271.SH", "enabled": False})["ok"]
    d = _endpoint("/alert/list", "GET")()
    g = next(x for x in d["groups"] if x["code"] == "600271.SH")
    assert g["frozen"] is True and g["enabled"] == 0 and g["lit"] == 0
    assert all(p["state"] == "CLOSED" for p in g["plans"])
    assert w({"action": "toggle_group", "code": "600271.SH", "enabled": True})["ok"]
    g2 = next(x for x in _endpoint("/alert/list", "GET")( )["groups"] if x["code"] == "600271.SH")
    assert g2["frozen"] is False and g2["lit"] == 2


def test_duplicate_is_idempotent(env):
    w = _endpoint("/alert/write")
    w({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH", "value": 7.0})
    r2 = w({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH", "value": 7.0})
    assert r2["ok"] and r2.get("duplicate") is True
    assert len(_doc(env)["plans"]) == 1


def test_remove(env):
    w = _endpoint("/alert/write")
    dp = w({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH", "value": 7.0})["dp_id"]
    assert w({"action": "remove", "dp_id": dp})["ok"] is True
    assert _doc(env)["plans"] == []
    assert w({"action": "remove", "dp_id": dp})["ok"] is False


def test_toggle_closes_without_deleting(env):
    w = _endpoint("/alert/write")
    dp = w({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH", "value": 7.0})["dp_id"]
    r = w({"action": "toggle", "dp_id": dp, "enabled": False})
    assert r["ok"] and r["enabled"] is False
    plans = _doc(env)["plans"]
    assert len(plans) == 1 and plans[0]["state"] == "CLOSED" and plans[0]["enabled"] is False
    assert w({"action": "toggle", "dp_id": dp, "enabled": True})["ok"] is True
    assert _doc(env)["plans"][0]["state"] == "PENDING"


def test_channels_written_to_meta(env):
    w = _endpoint("/alert/write")
    r = w({"action": "channels", "channels": {"qq": False}})
    assert r["ok"] and r["channels"]["qq"] is False
    assert _doc(env).get("meta", {}).get("channels", {}).get("qq") is False


def test_l1_type_forces_wake_exit(env):
    w = _endpoint("/alert/write")
    r = w({"action": "add", "type": "INDEX_PCT_BELOW", "value": 2.5, "exit": "L2"})
    assert r["ok"] is False and "L1" in r["error"]
    r2 = w({"action": "add", "type": "INDEX_PCT_BELOW", "value": 2.5})
    assert r2["ok"] and r2["entry"]["exit"] == "L1"
    e = _doc(env)["plans"][0]
    assert e["severity"] == "alert" and e["condition"]["terms"][0]["metric"] == "index_pct"


def test_l2_type_rejects_l1(env):
    r = _endpoint("/alert/write")({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH",
                                  "value": 7.0, "exit": "L1"})
    assert r["ok"] is False and "L2" in r["error"]


def test_dynamic_required_for_line_alerts(env):
    w = _endpoint("/alert/write")
    r = w({"action": "add", "type": "LINE_BELOW", "code": "600271.SH", "line": "white"})
    assert r["ok"] is False and "dynamic" in r["error"]
    r2 = w({"action": "add", "type": "LINE_BELOW", "code": "600271.SH", "line": "white", "dynamic": True})
    assert r2["ok"] and r2["added"]


def test_price_alert_requires_value(env):
    r = _endpoint("/alert/write")({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH"})
    assert r["ok"] is False and "数值" in r["error"]


def test_default_order_by_nearest(env):
    """默认排序 = 离防线越近越前（主人 2026-11-07 04:1x 定）。"""
    (env["dir"] / "watchlist_quotes.json").write_text(json.dumps({"quotes": {
        "600271.SH": {"price": 7.27},   # 距 7.0 约 3.9%
        "600001.SH": {"price": 7.05},   # 0.7%
        "600002.SH": {"price": 9.00},   # 28.6%
    }}), encoding="utf-8")
    w = _endpoint("/alert/write")
    for code in ("600271.SH", "600001.SH", "600002.SH"):
        assert w({"action": "add", "type": "PRICE_BELOW", "code": code, "value": 7.0})["ok"]
    keys = [g["key"] for g in _endpoint("/alert/list", "GET")()["groups"]]
    assert keys == ["600001.SH", "600271.SH", "600002.SH"], keys


def test_reorder_and_frozen_keeps_position(env):
    """拖动排序落库；冻结一张卡不改变它的位置（主人 2026-11-07）。"""
    w = _endpoint("/alert/write")
    for code in ("600271.SH", "600001.SH", "600002.SH"):
        assert w({"action": "add", "type": "PRICE_BELOW", "code": code, "value": 7.0})["ok"]
    keys = [g["key"] for g in _endpoint("/alert/list", "GET")()["groups"]]
    assert len(keys) == 3
    assert w({"action": "reorder_cards", "order": list(reversed(keys))})["ok"]
    assert [g["key"] for g in _endpoint("/alert/list", "GET")()["groups"]] == list(reversed(keys))
    target = keys[0]
    assert w({"action": "toggle_group", "code": target, "exit": "", "enabled": False})["ok"]
    d = _endpoint("/alert/list", "GET")()
    assert [g["key"] for g in d["groups"]] == list(reversed(keys)), "冻结后位置变了"
    assert next(g for g in d["groups"] if g["key"] == target)["frozen"] is True


def test_unknown_action_rejected(env):
    r = _endpoint("/alert/write")({"action": "delete_all"})
    assert r["ok"] is False and "action" in r["error"]


def test_origin_manual_by_default_and_listed(env):
    """2026-11-11：面板新增一律 manual（会推送）；三值枚举由后端下发。"""
    r = _endpoint("/alert/write")({"action": "add", "type": "PRICE_BELOW",
                                   "code": "600271.SH", "value": 7.0})
    assert r["ok"] and r["origin"] == "manual"
    assert _doc(env)["plans"][0]["origin"] == "manual"
    d = _endpoint("/alert/list", "GET")()
    assert {x["code"] for x in d["enums"]["origins"]} == {"manual", "review", "auto"}
    assert set(d["enums"]["notify_origins"]) == {"manual", "review"}
    p = d["plans"][0]
    assert p["origin"] == "manual" and p["origin_cn"] == "手动" and p["notify"] is True
    assert d["stats"]["by_origin"]["manual"] == 1


def test_origin_rejects_unknown_value(env):
    r = _endpoint("/alert/write")({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH",
                                   "value": 7.0, "origin": "pool"})
    assert r["ok"] is False and "origin" in r["error"]


def test_auto_origin_is_silent_but_visible(env):
    """auto 条目面板照常可查（不删、不藏），但不推送；卡片给出会推送条数。"""
    r = _endpoint("/alert/write")({"action": "add", "type": "PRICE_BELOW",
                                   "code": "600271.SH", "value": 7.0})
    assert r["ok"]
    ctx = PluginContext(load_manifest(PLUGIN_DIR))
    code, _ = B.STORE.add_plan({"dp_id": "AL-PRICE_BELOW-600271.SH-6.8",
                                "theme": "航天信息 跌破动能下", "level_tag": "动能下",
                                "condition": {"logic": "AND", "terms": [
                                    {"metric": "stock_price", "code": "600271.SH",
                                     "op": "<", "value": 6.8}]},
                                "confirm_points": 1, "window": "09:35-14:55",
                                "severity": "notify"},
                               source="bootstrap", exit_="L2", origin="auto", ctx=ctx)
    assert code == "added"
    d = _endpoint("/alert/list", "GET")()
    auto = next(p for p in d["plans"] if p["origin"] == "auto")
    assert auto["origin_cn"] == "自选池" and auto["notify"] is False
    g = next(x for x in d["groups"] if x["code"] == "600271.SH")
    assert g["total"] == 2 and g["push"] == 1


def test_backend_never_imports_order_chain():
    src = open(os.path.join(ROOT, "app", "plugins", "alert", "backend.py"), encoding="utf-8").read()
    names = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module or "")
    flat = " ".join(names)
    for banned in ("cond_watch", "app.core.paper", "PaperOrderService", "broker"):
        assert banned not in flat, "预警插件不得引入下单链：%s" % banned


def test_alert_plugin_has_no_engine_sys_path_dependency():
    """批 2b：alert 插件自包含，禁止 sys.path 注入与旧引擎模块直接 import。"""
    for fname in ("backend.py", "decisions.py", "store.py", "builder.py", "schema.py", "wake_switch.py"):
        src = (PLUGIN_DIR / fname).read_text(encoding="utf-8")
        assert "sys.path" not in src, f"{fname} 不得改 sys.path"
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(("common", "executor", "buy_module")), (
                    f"{fname} 不得 import 旧引擎模块: {node.module}"
                )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name not in ("add_alert", "alert_store") and not alias.name.startswith(("common.", "executor.", "buy_module.")), (
                        f"{fname} 不得 import 旧引擎模块: {alias.name}"
                    )


def test_write_refused_without_ctx(env):
    """register(None) 下所有写操作拒绝且不写盘。"""
    r = _endpoint("/alert/write", ctx=None)({"action": "add", "type": "PRICE_BELOW",
                                             "code": "600271.SH", "value": 7.0})
    assert r["ok"] is False
    assert not env["store"].exists()


def test_unified_live_hub_covers_uncovered_stock_index_and_review_close(env):
    """统一 LiveQuoteHub 覆盖未进 watchlist_quotes 的预警票、INDEX_PCT_BELOW 与收盘确认 review_close。"""
    import types

    real_ctx = PluginContext(load_manifest(PLUGIN_DIR))

    class _HubQuotes:
        def __init__(self):
            self.map_calls = []
            self.idx_calls = 0

        def live_quotes_map(self, codes=None, *, include_etf=False, wait_s=0.0, **_kw):
            self.map_calls.append((list(codes or []), include_etf))
            return {
                "300750.SZ": {
                    "code": "300750.SZ",
                    "price": 205.0,
                    "pre_close": 200.0,
                    "pct": 2.50,
                    "change_pct": 2.50,
                    "low": 199.5,
                    "high": 206.0,
                    "open": 201.0,
                    "asof": "2026-12-10 15:00:02",
                    "source": "eltdx:ashares",
                },
            }

        def live_indices(self, *, wait_s=0.0, **_kw):
            self.idx_calls += 1
            return {
                "880008.SH": {
                    "code": "880008.SH",
                    "price": 5100.0,
                    "pre_close": 5200.0,
                    "pct": -1.92,
                    "change_pct": -1.9231,
                    "asof": "2026-12-10 15:00:02",
                    "source": "eltdx:indices",
                },
            }

    class _FakeHubCtx:
        def __init__(self):
            self.quotes = _HubQuotes()
            self.trade_clock = types.SimpleNamespace(
                market_phase=lambda: "post_close",
                expected_data_date8=lambda: "20261210",
                status=lambda: {"today": "20261210"},
            )

        def __getattr__(self, name):
            return getattr(real_ctx, name)

    ctx = _FakeHubCtx()
    # 写一份昨日陈旧 watchlist_quotes.json，验证不会误覆盖/误给未命中票用陈旧价
    (env["dir"] / "watchlist_quotes.json").write_text(json.dumps({
        "asof": "2026-12-09 15:00:00",
        "quotes": {"600271.SH": {"price": 7.27, "low": 7.0}},
    }), encoding="utf-8")

    w = _endpoint("/alert/write", ctx=ctx)
    # 1) 300750.SZ 不在 watchlist_quotes.json，但被 LiveQuoteHub 覆盖
    r1 = w({"action": "add", "type": "PRICE_BELOW", "code": "300750.SZ", "name": "宁德时代", "value": 200.0})
    assert r1["ok"] and r1["added"] is True
    assert r1["warnings"] == [], f"已被统一中枢覆盖不应报无行情警告：{r1['warnings']}"
    assert r1["entry"]["quote_covered"] is True

    # 2) INDEX_PCT_BELOW 通过 live_indices 取到全A涨跌幅
    r2 = w({"action": "add", "type": "INDEX_PCT_BELOW", "value": 2.5})
    assert r2["ok"]

    # 3) 600271.SH 仅在昨日陈旧 watchlist_quotes.json 中 → 应拒收陈旧价
    r3 = w({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH", "value": 7.0})
    assert r3["ok"] and r3["entry"]["quote_covered"] is False

    lst = _endpoint("/alert/list", "GET", ctx=ctx)()
    by_kind = {(p["code"], p["kind"]): p for p in lst["plans"]}
    p_stk = by_kind[("300750.SZ", "PRICE_BELOW")]
    assert p_stk["dist_pct"] == 2.5
    assert "+2.5%" in p_stk["badge"]

    p_idx = by_kind[("880008.SH", "INDEX_PCT_BELOW")]
    assert p_idx["dist_pct"] == pytest.approx(-1.9231)
    assert "-1.9%" in p_idx["badge"]
    assert ctx.quotes.idx_calls >= 1

    # 4) review_close 用统一中枢的 low=199.5 / close=205.0 vs level=200.0 → 回踩不破
    rev = w({"action": "review_close"})
    assert rev["ok"] is True
    assert rev["trade_date"] == "20261210"
    assert rev["stats"]["回踩不破"] == 1

    # 5) alert/health 覆盖率包含 300750.SZ，仅 600271.SH 未覆盖
    hl = _endpoint("/alert/health", "GET", ctx=ctx)()
    assert "300750.SZ" not in hl["uncovered"]
    assert "600271.SH" in hl["uncovered"]


def test_alert_frontend_has_inflight_refresh_guard():
    src = (PLUGIN_DIR / "frontend.js").read_text(encoding="utf-8")
    assert "st.loading" in src
    assert "if (st.loading && !force) return;" in src
    assert "refresh: () => load(false)" in src


def test_reverse_t_deviation_alert_add_and_list(env):
    r = _endpoint("/alert/write")({
        "action": "add", "type": "REVERSE_T_DEVIATION",
        "code": "600271.SH", "name": "航天信息",
    })
    assert r["ok"] and r["added"] is True
    e = _doc(env)["plans"][0]
    assert e["exit"] == "L2"
    assert e["kind"] == "REVERSE_T_DEVIATION"
    assert e["window"] == "09:40-14:40"
    assert e["confirm_points"] >= 2
    assert e["condition"]["terms"][0]["metric"] == "reverse_t_excess_pct"
    assert e["condition"]["terms"][0]["value"] == 5.0
    d = _endpoint("/alert/list", "GET")()
    assert any(x["code"] == "REVERSE_T_DEVIATION" and x["name"] == "反T偏离" for x in d["enums"]["types"])


def test_trigger_desc_for_various_alert_types(env):
    w = _endpoint("/alert/write")
    assert w({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH", "name": "航天信息", "value": 37.197})["ok"]
    assert w({"action": "add", "type": "PRICE_ABOVE", "code": "600271.SH", "name": "航天信息", "value": 52.6})["ok"]
    assert w({"action": "add", "type": "LINE_BELOW", "code": "600271.SH", "name": "航天信息", "line": "white", "dynamic": True})["ok"]
    assert w({"action": "add", "type": "LINE_BELOW", "code": "600271.SH", "name": "航天信息", "line": "yellow", "dynamic": True})["ok"]
    assert w({"action": "add", "type": "MA_BELOW", "code": "600271.SH", "name": "航天信息", "ma": "ma20", "dynamic": True})["ok"]
    assert w({"action": "add", "type": "MA_ABOVE", "code": "600271.SH", "name": "航天信息", "ma": "ma10", "dynamic": True})["ok"]
    assert w({"action": "add", "type": "LINE_TOUCH_HOLD", "code": "600271.SH", "name": "航天信息", "line": "white"})["ok"]
    assert w({"action": "add", "type": "CHANGE_PCT", "code": "600271.SH", "name": "航天信息", "value": 5.0, "dir": "up"})["ok"]

    d = _endpoint("/alert/list", "GET")()
    by_id = {p["dp_id"]: p for p in d["plans"]}
    assert by_id["AL-PRICE_BELOW-600271.SH-37.197"]["trigger_desc"] == "跌破 37.197 元"
    assert by_id["AL-PRICE_ABOVE-600271.SH-52.6"]["trigger_desc"] == "突破 52.600 元"
    assert by_id["AL-LINE_BELOW-600271.SH-white"]["trigger_desc"] == "跌破白线（动态）"
    assert by_id["AL-LINE_BELOW-600271.SH-yellow"]["trigger_desc"] == "跌破黄线（动态）"
    assert by_id["AL-MA_BELOW-600271.SH-ma20"]["trigger_desc"] == "跌破 MA20（动态）"
    assert by_id["AL-MA_ABOVE-600271.SH-ma10"]["trigger_desc"] == "突破 MA10（动态）"
    assert by_id["AL-LINE_TOUCH_HOLD-600271.SH-white"]["trigger_desc"] == "回踩白线不破"
    assert by_id["AL-CHANGE_PCT-600271.SH-up5"]["trigger_desc"] == "涨幅触发 +5.0%"
    # badge 口径不变：不得外露裸阈值数字
    assert "37.197" not in by_id["AL-PRICE_BELOW-600271.SH-37.197"]["badge"]


def test_expiry_add_list_and_update_expiry(env):
    import datetime as _dt
    w = _endpoint("/alert/write")
    r = w({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH", "name": "航天信息", "value": 7.0, "ttl_days": 30})
    assert r["ok"] and r["added"] is True
    dp_id = r["dp_id"]
    today = _dt.date.today()
    exp30 = (today + _dt.timedelta(days=30)).strftime("%Y-%m-%d")

    raw = _doc(env)["plans"][0]
    assert raw["ttl_days"] == 30 and raw["expires_at"] == exp30

    d = _endpoint("/alert/list", "GET")()
    p = d["plans"][0]
    assert p["created_at"] and p["updated_at"]
    assert p["ttl_days"] == 30 and p["expires_at"] == exp30
    assert p["days_elapsed"] == 0 and p["days_remaining"] == 30 and p["expired_ttl"] is False

    # update_expiry 改 15 天，写盘并记一条 alert_flow
    r2 = w({"action": "update_expiry", "dp_id": dp_id, "ttl_days": 15})
    assert r2["ok"] is True and r2["ttl_days"] == 15
    exp15 = (today + _dt.timedelta(days=15)).strftime("%Y-%m-%d")
    assert r2["expires_at"] == exp15
    assert _doc(env)["plans"][0]["ttl_days"] == 15
    flows = B.STORE.read_flow(10)
    assert any("调整有效期" in str(f.get("reason") or "") for f in flows)

    # 切长期有效
    r3 = w({"action": "update_expiry", "dp_id": dp_id, "ttl_days": None, "expires_at": None})
    assert r3["ok"] is True and r3["ttl_days"] is None and r3["expires_at"] is None
    assert r3["entry"]["days_remaining"] is None and r3["entry"]["expired_ttl"] is False

    # 指定过去到期日 → expired_ttl=True
    past = (today - _dt.timedelta(days=2)).strftime("%Y-%m-%d")
    r4 = w({"action": "update_expiry", "dp_id": dp_id, "expires_at": past})
    assert r4["ok"] is True and r4["expires_at"] == past
    assert r4["entry"]["expired_ttl"] is True and r4["entry"]["days_remaining"] == -2

    # 非法参数校验
    assert w({"action": "update_expiry", "dp_id": "", "ttl_days": 10})["ok"] is False
    assert w({"action": "update_expiry", "dp_id": "NO-SUCH", "ttl_days": 10})["ok"] is False
    assert w({"action": "update_expiry", "dp_id": dp_id, "ttl_days": 0})["ok"] is False
    assert w({"action": "update_expiry", "dp_id": dp_id, "ttl_days": 366})["ok"] is False
    assert w({"action": "update_expiry", "dp_id": dp_id, "ttl_days": True})["ok"] is False
    assert w({"action": "update_expiry", "dp_id": dp_id, "expires_at": "2026/12/31"})["ok"] is False
    assert w({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH", "value": 6.5, "ttl_days": 999})["ok"] is False


def test_condition_text_pure_chinese_no_snake_case(env):
    import re
    from app.plugins.alert import views as V

    w = _endpoint("/alert/write")
    assert w({"action": "add", "type": "PRICE_BELOW", "code": "600271.SH", "name": "航天信息", "value": 17.837})["ok"]
    assert w({"action": "add", "type": "LINE_BELOW", "code": "600271.SH", "name": "航天信息", "line": "white", "dynamic": True})["ok"]
    assert w({"action": "add", "type": "MA_BELOW", "code": "600271.SH", "name": "航天信息", "ma": "ma20", "dynamic": True})["ok"]
    assert w({"action": "add", "type": "LINE_TOUCH_HOLD", "code": "600271.SH", "name": "航天信息", "line": "yellow"})["ok"]
    assert w({"action": "add", "type": "REVERSE_T_DEVIATION", "code": "600271.SH", "name": "航天信息"})["ok"]
    assert w({"action": "add", "type": "INDEX_PRICE_BELOW", "value": 3600})["ok"]
    assert w({"action": "add", "type": "AMV_LEVEL_BELOW", "value": 100})["ok"]
    assert w({"action": "add", "type": "BREADTH_UP_BELOW", "value": 30})["ok"]

    d = _endpoint("/alert/list", "GET")()
    by_id = {p["dp_id"]: p for p in d["plans"]}
    assert by_id["AL-PRICE_BELOW-600271.SH-17.837"]["condition_text"] == "股价低于 17.837 元"
    assert by_id["AL-LINE_BELOW-600271.SH-white"]["condition_text"] == "股价低于白线"
    assert by_id["AL-MA_BELOW-600271.SH-ma20"]["condition_text"] == "股价低于20日均线"
    assert " 且 " in by_id["AL-LINE_TOUCH_HOLD-600271.SH-yellow"]["condition_text"]
    assert "黄线" in by_id["AL-LINE_TOUCH_HOLD-600271.SH-yellow"]["condition_text"]

    for p in d["plans"]:
        ct = p["condition_text"]
        assert ct and not re.search(r"[a-z]+_[a-z]+", ct, re.I), f"condition_text 含英文下划线: {ct}"

    assert V._format_condition_cn([{"metric": "stock_low", "op": "<=", "value": 10.5}]) == "最低价不高于 10.5 元"
    assert V._format_condition_cn([{"metric": "stock_high", "op": ">=", "value": 12.0}]) == "最高价不低于 12 元"
    assert V._format_condition_cn([{"metric": "stock_close", "op": "cross_down", "line": "ek_open", "value": 0}]) == "收盘价跌破动能K下沿"
    assert V._format_condition_cn([{"metric": "pct_chg", "op": ">", "value": 3.5}]) == "涨跌幅高于 3.5%"
    assert V._format_condition_cn([{"metric": "reverse_t_dev", "op": ">=", "value": 5}]) == "反T偏离不低于 5%"
    assert V._format_condition_cn([{"metric": "amv_level", "op": "<", "value": 120}]) == "活跃市值低于 120"
    assert V._format_condition_cn([{"metric": "amv_ma_gap", "op": "<", "value": -2.5}]) == "活跃市值距10日线低于 -2.5"
    assert V._format_condition_cn([{"metric": "stock_price", "op": "cross_up", "line": "ek_close", "value": 0}]) == "股价突破动能K上沿"
    assert not re.search(r"[a-z]+_[a-z]+", V._format_condition_cn([{"metric": "unknown_field_x", "op": "==", "value": 1}]))


def test_panel_l1_delivery_prefers_qq_with_legacy_wake_fallback():
    from app.plugins.alert import schema as AS
    from app.plugins.alert import views as V

    # A1 + A4: exit=L1 且 qq 为 dict → 顶层与 _delivery_view 均取 qq 格
    dv_both = {
        "page": {"ok": True},
        "wake": {"ok": True, "via": "agent_wake"},
        "qq": {
            "ok": True,
            "status": "confirmed",
            "msg_id": "MSG-L1-99",
            "msg_ts": "2026-12-25T13:00:02+08:00",
            "sent_at": "2026-12-25 13:00:02",
            "via": "panel_notify",
        },
        "exit": "L1",
    }
    norm_ok = AS.normalize_delivery(dv_both, "L1")
    assert norm_ok["status"] == AS.DELIVERY_CONFIRMED
    assert norm_ok["status_cn"] == "已确认"
    assert norm_ok["msg_id"] == "MSG-L1-99"
    assert norm_ok["msg_ts"] == "2026-12-25T13:00:02+08:00"

    view_ok = V._delivery_view({"exit": "L1", "last_hit": {"ts": "2026-12-25 13:00:02", "delivery": dv_both}})
    assert view_ok["status"] == AS.DELIVERY_CONFIRMED
    assert view_ok["msg_id"] == "MSG-L1-99"
    assert view_ok["sent_at"] == "2026-12-25 13:00:02"
    assert view_ok["via"] == "panel_notify"
    assert view_ok["ok"] is True

    # wake 成功但 qq 失败 → 如实记未送达
    dv_qq_fail = {
        "wake": {"ok": True, "via": "agent_wake"},
        "qq": {"ok": False, "status": "failed", "via": "panel_notify"},
        "exit": "L1",
    }
    norm_fail = AS.normalize_delivery(dv_qq_fail, "L1")
    assert norm_fail["status"] == AS.DELIVERY_FAILED
    view_fail = V._delivery_view({"exit": "L1", "last_hit": {"ts": "2026-12-25 13:00:02", "delivery": dv_qq_fail}})
    assert view_fail["status"] == AS.DELIVERY_FAILED
    assert view_fail["ok"] is False

    # A2: exit=L1 无 qq 格（老数据）→ 仍读 wake 格
    dv_legacy = {"wake": {"ok": True, "via": "agent_wake"}, "exit": "L1"}
    norm_leg = AS.normalize_delivery(dv_legacy, "L1")
    assert norm_leg["status"] == AS.DELIVERY_QUEUED
    view_leg = V._delivery_view({"exit": "L1", "last_hit": {"ts": "2026-12-20 10:00:00", "delivery": dv_legacy}})
    assert view_leg["status"] == AS.DELIVERY_QUEUED
    assert view_leg["via"] == "agent_wake"
    assert view_leg["ok"] is True

    # A3: exit=L2 与 silent 分支不变
    norm_l2 = AS.normalize_delivery({"qq": {"ok": True, "msg_id": "M2"}, "exit": "L2"}, "L2")
    assert norm_l2["status"] == AS.DELIVERY_CONFIRMED and norm_l2["msg_id"] == "M2"
    norm_sil = AS.normalize_delivery({"silent": {"ok": True}, "exit": "L1"}, "L1")
    assert norm_sil["status"] == AS.DELIVERY_SILENT
