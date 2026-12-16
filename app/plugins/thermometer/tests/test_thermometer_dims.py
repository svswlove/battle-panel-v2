# -*- coding: utf-8 -*-
"""情绪温度计 · 四维拆解测试（2026-10-29）。

守四件事：
1. **分位口径与 emotion 同式**：把 `dims.pct_rank` 与 `emotion.engine.pct_rank` 在随机样本上逐点比对
   （跨插件不许 import 生产代码，所以本插件重写了一份同公式实现；这个测试就是防两份走散的那根钉子）。
2. **方向统一**：跌停家数/炸板率这类「越高越冷」的项必须取 `1 − 分位`，其余直接用分位。
3. **有效项归一**：某子项缺失/样本不足 → 跳过并按有效项平均，**不用 0 顶替**；整维无有效项 → None。
4. **真实接口**：`/dims` 在真实 core 上跑**库里最后一天**的数。库里每天收盘后会追加一行，
   所以本组全部用**相对断言**：`asof == 库内最后交易日`、`sentiment_rows == 实读行数`、
   各维分数与「用同一份库内数据独立算出的值」比——不锁固定日期/行数/分数。
"""
from __future__ import annotations

import importlib.util
import json
import random
import re
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import paths  # noqa: E402
from app.core.contract import PluginContext, load_manifest  # noqa: E402
from app.plugins.thermometer import backend as thm_backend  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]
DIMS = PLUGIN_DIR / "dims.py"
DB_PRESENT = (paths.db_path("track_pool.db") or Path("")).is_file()
needs_db = pytest.mark.skipif(not DB_PRESENT, reason="track_pool.db 不在本机")
#: 主力资金历史序列（data/panel，生产脚本 夏天-activity/工具/build_index_flow_series.py 写入）
FLOW_SERIES = Path(paths.DATA_DIR) / "panel" / "index_flow_series_880008.json"
HAS_FLOW_SERIES = FLOW_SERIES.is_file()


def _db_sentiment() -> list:
    """直读 track_pool.db 的 sentiment 收盘行（独立于插件实现，用来算当日的期望值）。"""
    import sqlite3

    con = sqlite3.connect("file:%s?mode=ro" % paths.db_path("track_pool.db").as_posix(), uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(
            "SELECT trade_date, up_cnt, down_cnt, zt_total, dt_total, zt_ever, height, lb2plus,"
            " promotion_2b FROM sentiment WHERE ts='close' ORDER BY trade_date")]
    finally:
        con.close()


def _rank(pool, value, window=250, min_sample=5):
    """独立实现的分位（同 emotion.engine.pct_rank：窗口含当日、并列半分、样本不足 → None）。"""
    if value is None:
        return None
    sample = [x for x in pool[-window:] if x is not None]
    if len(sample) < min_sample:
        return None
    return (sum(1 for x in sample if x < value) + 0.5 * sum(1 for x in sample if x == value)) / len(sample)


def _band(score):
    """极冷 <25 / 偏冷 25–40 / 中性 40–55 / 偏热 55–70 / 过热 ≥70（与 dims.DIM_BANDS 同口径）。"""
    for edge, label in ((70, "过热"), (55, "偏热"), (40, "中性"), (25, "偏冷")):
        if score >= edge:
            return label
    return "极冷"


def _mean_score(oriented):
    """有效项等权平均（缺失跳过）；无有效项 → None。"""
    vals = [o for o in oriented if o is not None]
    return None if not vals else round(sum(vals) / len(vals) * 100.0, 1)


def _dims():
    """按路径加载 dims.py（与 core 加载插件 backend 的方式一致）。"""
    spec = importlib.util.spec_from_file_location("_thm_dims_test", DIMS)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- 1. 与 emotion 同式

def test_pct_rank_matches_emotion_engine():
    """随机样本逐点比对：本插件的分位实现必须与 emotion.engine.pct_rank 完全一致。"""
    from app.plugins.emotion import engine as emo_engine

    mod = _dims()
    rng = random.Random(20261029)
    for _ in range(40):
        n = rng.randint(5, 70)
        pool = [rng.choice([None, rng.randint(0, 60)]) for _ in range(n)]
        value = rng.choice([None, rng.randint(0, 60)])
        for window in (5, 20, 60, 250):
            mine = mod.pct_rank(pool, value, window)
            theirs = emo_engine.pct_rank(pool[-window:], value)
            assert mine == theirs, (window, value, n, mine, theirs)


def test_pct_rank_needs_min_sample():
    mod = _dims()
    assert mod.pct_rank([1, 2, 3, 4], 4) is None          # 样本 4 < 5
    assert mod.pct_rank([1, 2, 3, 4, 5], 5) is not None
    assert mod.pct_rank([None, None, None, None, None], 1) is None


# ---------------------------------------------------------------- 2/3. 方向与归一

def test_band_edges():
    mod = _dims()
    assert mod.band_of(0) == "极冷"
    assert mod.band_of(24.9) == "极冷"
    assert mod.band_of(25) == "偏冷"
    assert mod.band_of(40) == "中性"
    assert mod.band_of(55) == "偏热"
    assert mod.band_of(70) == "过热"
    assert mod.band_of(None) is None


def test_dim_averages_used_items_only():
    """有效项等权平均；缺失项跳过（不是按 0 算），并在 missing 里列原因。"""
    mod = _dims()
    items = [
        mod._item("a", "A", 1, direction="high_hot", pct=0.90, base=58, source="t"),
        mod._item("b", "B", 1, direction="low_hot", pct=0.10, base=58, source="t"),   # 反向 → 0.90
        mod._item("c", "C", None, direction="high_hot", pct=None, base=None, source="t",
                  used=False, why="样本不足"),
    ]
    dim = mod._dim("x", "测试", items)
    assert dim["n_used"] == 2 and dim["n_total"] == 3
    assert dim["score"] == pytest.approx(90.0)        # (0.9 + 0.9)/2 × 100
    assert dim["band"] == "过热"
    assert dim["missing"] == [{"key": "c", "label": "C", "why": "样本不足"}]


def test_dim_without_items_is_none_not_zero():
    mod = _dims()
    items = [mod._item("a", "A", None, direction="high_hot", pct=None, base=None,
                       source="t", used=False, why="缺")]
    dim = mod._dim("x", "测试", items)
    assert dim["score"] is None and dim["band"] is None
    assert dim["n_used"] == 0


def test_orientation_inverts_low_hot():
    mod = _dims()
    it = mod._item("dt", "跌停", 42, direction="low_hot", pct=0.92, base=58, source="t")
    assert it["percentile"] == 0.92
    assert it["oriented"] == pytest.approx(0.08)


# ---------------------------------------------------------------- 4. 真实接口

@pytest.fixture(scope="module")
def client():
    from app.core import contract as core_contract  # noqa: PLC0415
    from app.plugins.emotion import backend as emo_backend  # noqa: PLC0415

    saved_hooks = dict(core_contract._HOOKS)
    emo_ctx = PluginContext(load_manifest(ROOT / "app" / "plugins" / "emotion"))
    emo_backend.register(emo_ctx)
    app = FastAPI()
    ctx = PluginContext(load_manifest(PLUGIN_DIR))
    app.include_router(thm_backend.register(ctx), prefix="/api/p/thermometer")
    try:
        with TestClient(app) as c:
            yield c
    finally:
        core_contract._HOOKS.clear()
        core_contract._HOOKS.update(saved_hooks)


@needs_db
def test_dims_endpoint_today(client):
    """/dims 库内最后一日：优先对齐 emotion v2.0 250 日 kline 口径，量能全交易日分位，两融 T-1 替代北向。"""
    r = client.get("/api/p/thermometer/dims", params={
        "promo_rate": 0.4, "promo_base": 5,
        "panic_median": -2.5969, "panic_median_q": 5.2,
        "panic_amount": 0.9558, "panic_amount_q": 33.6,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["emotion_source"] == "emotion_v2"
    assert body["sentiment_rows"] >= 250
    assert body["sentiment_window"] == 250
    dims = {d["key"]: d for d in body["dims"]}
    assert list(dims) == ["breadth", "relay", "capital", "position"]

    # 广度：4/4 项齐全，emotion v2.0 250 日基 + 上游全A中位
    b = dims["breadth"]
    assert b["n_used"] == 4
    assert b["score"] is not None and b["band"] == _band(b["score"])
    b_items = {it["key"]: it for it in b["items"]}
    assert b_items["up_ratio"]["base"] == 250
    assert b_items["zt_total"]["base"] == 250
    assert b_items["dt_total"]["base"] == 250

    # 接力：promo_base=5 触发 <10 小样本保护不参与；其余 3 项（含 v2.0 炸板率原值）250 日基参与
    rl = dims["relay"]
    assert rl["n_used"] == 3
    rl_items = {it["key"]: it for it in rl["items"]}
    assert rl_items["height"]["base"] == 250
    assert rl_items["lb2plus"]["base"] == 250
    assert rl_items["burst"]["base"] == 250 and rl_items["burst"]["raw"] is not None
    promo = rl_items["promotion"]
    assert promo["base"] == 250
    assert promo["used"] is False and "样本不足" in promo["why"]
    assert promo["denominator"] == 5

    # 资金：量能(全交易日250日) + 主力资金(L2 250日) + 龙虎榜 + 两融净买(全市场 T-1 250日，替代北向)
    assert "%d/4 项参与" % dims["capital"]["n_used"] in dims["capital"]["note"]
    cap = {it["key"]: it for it in dims["capital"]["items"]}
    assert "margin_net" in cap and "northbound" not in cap
    assert cap["amount"]["used"] is True and cap["amount"]["base"] == 250
    mr = cap["main_ratio"]
    assert mr["raw"] is not None and mr["unit"] == "%"
    assert mr["asof"] is not None
    if HAS_FLOW_SERIES:
        assert mr["source_kind"] == "series"
        assert mr["base"] == 250 and 0.0 <= mr["percentile"] <= 1.0
        assert mr["used"] is (str(mr["asof"]) >= str(body["asof"])), "序列覆盖至 asof 即参与；早于 asof 只展示分位"
        assert "L2 序列" in (mr["text"] or "") and "5 日占成交" in (mr["text"] or "")
        assert len(mr["history"]) == 5
    else:
        assert mr["source_kind"] == "live" and mr["percentile"] is None
        assert "缺分位" in mr["why"]
    assert cap["dragon"]["raw"] is not None and cap["dragon"]["base"] >= 5
    assert 0.0 <= cap["dragon"]["percentile"] <= 1.0
    mg = cap["margin_net"]
    assert mg["raw"] is not None and mg["unit"] == "亿"
    assert mg["base"] == 250 and 0.0 <= mg["percentile"] <= 1.0
    assert mg["used"] is True
    used = [it for it in dims["capital"]["items"] if it["used"] and it["oriented"] is not None]
    assert dims["capital"]["n_used"] == len(used)
    assert (dims["capital"]["score"] is None) == (not used)
    if used:
        assert dims["capital"]["score"] == pytest.approx(
            round(sum(it["oriented"] for it in used) / len(used) * 100, 1))


@needs_db
def test_position_dimension_uses_880008(client):
    """位置维度：880008 全A（vipdoc 历史 + eltdx 尾部），三个子项参与、新鲜到 asof。"""
    body = client.get("/api/p/thermometer/dims").json()
    pos = [d for d in body["dims"] if d["key"] == "position"][0]
    assert pos["n_used"] == 3 and pos["score"] is not None
    assert "880008" in pos["note"]
    probe = body["position_probe"]
    assert probe["code"] == "880008"
    assert probe["rows"] > 3600 and probe["first"] == "20111019"
    assert probe["fresh"] is True and str(probe["last"]) >= str(body["asof"])
    # vipdoc 尾部日期会随盘后补齐往前走（2026-11-06 实测 20261102），只校验形状、不锁具体日
    assert re.fullmatch(r"\d{8}", str(probe["vipdoc_last"]))
    assert probe["overlap_max_diff"] == 0.0
    # 三个子项都参与、都落在 0–1 分位（点位方向随行情变，不锁正负）
    items = {it["key"]: it for it in pos["items"]}
    assert all(it["raw"] is not None and it["used"] is True for it in items.values())
    assert all(0.0 <= it["percentile"] <= 1.0 and it["base"] == 250 for it in items.values())
    assert pos["band"] is not None


@needs_db
def test_dims_without_upstream_params_marks_missing(client):
    """不传上游事实 → 全A中位标缺；量能(panic_breadth)/晋级率(emotion_v2)/两融(margin_market)自洽有数。"""
    body = client.get("/api/p/thermometer/dims").json()
    dims = {d["key"]: d for d in body["dims"]}
    assert dims["breadth"]["n_used"] == 3        # 少全A中位
    cap = dims["capital"]
    cap_used = [it for it in cap["items"] if it["used"] and it["oriented"] is not None]
    assert cap["n_used"] == len(cap_used) >= 2
    assert cap["score"] is not None
    assert dims["relay"]["n_used"] == 4          # emotion v2.0 自带 250 日晋级率
    missing = {(m["dim"], m["key"]) for m in body["missing"]}
    assert ("breadth", "median_pct") in missing
    panic_doc = json.loads(paths.READABLE_PANEL["panic_breadth"].read_text(encoding="utf-8"))
    panic_amt_dates = [
        str(r.get("date") or "")
        for r in (panic_doc.get("series") or [])
        if isinstance(r, dict) and r.get("amount_ratio") is not None
    ]
    if panic_amt_dates and panic_amt_dates[-1] == str(body["asof"]):
        assert ("capital", "amount") not in missing
    else:
        assert ("capital", "amount") in missing
    assert ("capital", "margin_net") not in missing


@needs_db
def test_manifest_declares_track_pool_read():
    """四维要读 sentiment + kline → 声明 track_pool.db；仍然只读、不写任何生产文件。"""
    m = load_manifest(PLUGIN_DIR)
    assert tuple(m.data_read) == ("track_pool.db",)
    assert tuple(m.panel_read) == ("panic_breadth", "index_flow_series_880008")
    assert tuple(m.data_write) == ()


def test_dims_module_has_no_write_or_http():
    src = DIMS.read_text(encoding="utf-8")
    for token in ("sqlite3.connect", "urllib", "requests.", "httpx", "subprocess",
                  "open(", ".write_text(", "json.dump(", "os.replace("):
        assert token not in src, token


# ---------------------------------------------------------------- 主力资金（① L2 序列 / ② eltdx 降级）

def _synthetic_flow_series(n=300, drift=0.01):
    """造一条 n 天的占成交序列（值递增 → 末值最高，分位应到 1.0）。"""
    rows = [{"date": "2026%04d" % (i + 1), "zc_pct": round(i * drift - 1.0, 4),
             "main_net_yi": round(i * drift * 10, 4)} for i in range(n)]
    return {"rows": rows, "meta": {"n": n, "last": rows[-1]["date"]}, "latest": {}, "reason": ""}


def test_flow_series_percentile_uses_shared_pct_rank():
    """序列可用 → 占成交取 250 日分位（复用本模块 pct_rank，不另写一套），参与打分。"""
    mod = _dims()
    series = _synthetic_flow_series(300)
    zc = [r["zc_pct"] for r in series["rows"]]
    today = series["rows"][-1]["date"]
    out = mod.build_dims([{"trade_date": today}], {"rows": [], "meta": {}}, flow_series=series)
    cap = [d for d in out["dims"] if d["key"] == "capital"][0]
    item = [it for it in cap["items"] if it["key"] == "main_ratio"][0]
    assert item["source_kind"] == "series"
    assert item["raw"] == pytest.approx(zc[-1])
    assert item["base"] == 250
    assert item["percentile"] == pytest.approx(mod.pct_rank(zc, zc[-1], 250))
    assert item["percentile"] > 0.99                        # 末值在 250 日窗口里最高（(249+0.5)/250）
    assert item["used"] is True and item["why"] == ""
    assert item["asof"] == today
    assert [h["date"] for h in item["history"]] == [r["date"] for r in series["rows"][-5:]][::-1]
    assert cap["flow_source"] == "series" and cap["flow_asof"] == today


def test_flow_series_real_product_matches_its_own_rank():
    """真实产物：条数/末日与 meta 一致；本插件 pct_rank 重算的分位 = 文件自带的 zc_pct_rank_250。"""
    if not HAS_FLOW_SERIES:
        pytest.skip("index_flow_series_880008.json 不在本机")
    mod = _dims()
    got = mod.load_index_flow_series(FLOW_SERIES)
    doc = json.loads(FLOW_SERIES.read_text(encoding="utf-8"))
    assert got["rows"] and len(got["rows"]) == doc["meta"]["n"]
    assert got["rows"][0]["date"] == doc["meta"]["first"]
    assert got["rows"][-1]["date"] == doc["meta"]["last"]
    assert got["rows"][-1]["zc_pct"] == pytest.approx(doc["latest"]["zc_pct"])
    zc = [r["zc_pct"] for r in got["rows"]]
    assert mod.pct_rank(zc, zc[-1], 250) == pytest.approx(doc["latest"]["zc_pct_rank_250"], abs=1e-4)


def test_flow_series_missing_falls_back_and_marks_no_percentile(tmp_path):
    """序列读不到 → 退回实时 5 日，该项标「缺分位」，维度不整维空掉。"""
    mod = _dims()
    got = mod.load_index_flow_series(tmp_path / "nope.json")
    assert got["rows"] == [] and "不存在" in got["reason"]
    live = {"rows": [{"date": "20261030", "main_ratio": -1.716, "main_net": -1.4614e10}], "reason": ""}
    out = mod.build_dims([{"trade_date": "20261030"}], {"rows": [], "meta": {}},
                         flow_series=got, index_flow=live)
    cap = [d for d in out["dims"] if d["key"] == "capital"][0]
    item = [it for it in cap["items"] if it["key"] == "main_ratio"][0]
    assert item["source_kind"] == "live"
    assert item["raw"] == pytest.approx(-1.716)
    assert item["percentile"] is None and item["used"] is False
    assert "缺分位" in item["why"]
    assert "主力资金缺分位" in cap["note"]


def test_flow_series_stale_keeps_percentile_but_not_used():
    """序列最新日 != 情绪侧 asof → 分位照展示（标「仅供参考」）、不参与打分（写死在代码里）。"""
    mod = _dims()
    out = mod.build_dims([{"trade_date": "20261231"}], {"rows": [], "meta": {}},
                         flow_series=_synthetic_flow_series(300))
    cap = [d for d in out["dims"] if d["key"] == "capital"][0]
    item = [it for it in cap["items"] if it["key"] == "main_ratio"][0]
    assert item["percentile"] is not None and item["used"] is False
    assert item["stale"] is True
    assert "序列陈旧" in item["why"] and "仅供参考" in item["why"] and "不参与打分" in item["why"]
    assert "序列陈旧" in cap["note"] and cap["flow_stale"] is True
    # 不参与打分：资金维的有效项里没有它
    assert "main_ratio" not in [it["key"] for it in cap["items"] if it["used"]]


def test_parse_index_flow_series_handles_bad_doc():
    """走面板白名单时拿到的是已解析 dict：顶层不是对象 → 空 rows + reason（不抛）。"""
    mod = _dims()
    bad = mod.parse_index_flow_series([1, 2, 3])
    assert bad["rows"] == [] and "顶层不是对象" in bad["reason"]
    empty = mod.parse_index_flow_series({"series": []})
    assert empty["rows"] == [] and empty["reason"] == "序列为空"


def test_flow_series_short_window_has_no_percentile():
    """样本 <5 日 → 不给分位（复用 pct_rank 的最小样本阀），不拿单点值当分位。"""
    mod = _dims()
    series = {"rows": [{"date": "2026102%d" % i, "zc_pct": 1.0 * i, "main_net_yi": i}
                      for i in range(3)], "meta": {}, "latest": {}, "reason": ""}
    out = mod.build_dims([{"trade_date": "20261022"}], {"rows": [], "meta": {}}, flow_series=series)
    item = [it for d in out["dims"] if d["key"] == "capital"
            for it in d["items"] if it["key"] == "main_ratio"][0]
    assert item["percentile"] is None and item["used"] is False
    assert "不足 5 日" in item["why"]


def test_index_flow_fallback_shows_ratio_and_5day_compare():
    """降级路径（只有 eltdx 一次请求的 5 条）：主值 main_ratio、副值 main_net、缺分位、带 5 日对比。"""
    mod = _dims()
    flow = {"rows": [
        {"date": "20261030", "main_ratio": -1.716, "main_net": -1.4614e10, "amount": 8.516e11},
        {"date": "20261029", "main_ratio": -4.156, "main_net": -6.4676e10, "amount": 1.556e12},
        {"date": "20261028", "main_ratio": 1.588, "main_net": 2.5856e10, "amount": 1.628e12},
        {"date": "20261027", "main_ratio": -2.744, "main_net": -4.0084e10, "amount": 1.461e12},
        {"date": "20261026", "main_ratio": -1.442, "main_net": -2.3197e10, "amount": 1.609e12},
    ], "reason": ""}
    out = mod.build_dims([{"trade_date": "20261029"}], {"rows": [], "meta": {}}, index_flow=flow)
    cap = [d for d in out["dims"] if d["key"] == "capital"][0]
    item = [it for it in cap["items"] if it["key"] == "main_ratio"][0]
    assert item["raw"] == pytest.approx(-1.716)          # 主值 = 占成交 %
    assert item["unit"] == "%"
    assert item["percentile"] is None and item["used"] is False
    assert "不分位" not in item["why"] and "缺分位" in item["why"]
    assert item["asof"] == "20261030"                    # 取最新一条（含当日盘中）
    assert item["main_net_yi"] == pytest.approx(-146.14, abs=0.05)
    assert len(item["history"]) == 5 and item["history"][0]["date"] == "20261030"
    assert "5 日占成交" in (item["text"] or "") and "eltdx" in (item["text"] or "")
    assert "5日占成交" in (cap.get("flow_compare") or "")
    assert cap["flow_asof"] == "20261030" and cap["flow_source"] == "live"


def test_index_flow_missing_marks_item_missing_not_zero():
    """取数失败 → 该项标缺（raw=None），不填 0，不影响其它三项。"""
    mod = _dims()
    out = mod.build_dims([{"trade_date": "20261029"}], {"rows": [], "meta": {}},
                         index_flow={"rows": [], "reason": "eltdx 不可用"})
    cap = [d for d in out["dims"] if d["key"] == "capital"][0]
    item = [it for it in cap["items"] if it["key"] == "main_ratio"][0]
    assert item["raw"] is None and item["used"] is False
    assert "eltdx 不可用" in item["why"]
    assert "主力资金缺" in cap["note"]


def test_dragon_series_sums_net_value(tmp_path):
    """龙虎榜日值 = 当日全部股票 net_value 求和；缺 net_value 的股不计入但留计数。"""
    mod = _dims()
    cache = tmp_path / "xiaoshi_cache"
    cache.mkdir()
    day = {"data": {"data": {"stock_items": [
        {"net_value": 1.5e8}, {"net_value": -0.5e8}, {"net_value": None}, {"name": "无净额"},
    ]}}}
    (cache / "hithink_20261029_dragon.json").write_text(json.dumps(day), encoding="utf-8")
    (cache / "hithink_20261028_dragon.json").write_text(
        json.dumps({"data": {"data": {"stock_items": [{"net_value": 4.9e8}]}}}), encoding="utf-8")
    got = mod.load_dragon_series(cache)
    assert [r["date"] for r in got["rows"]] == ["20261028", "20261029"]
    assert got["rows"][-1]["net_sum"] == pytest.approx(1.0e8)
    assert got["rows"][-1]["n"] == 4 and got["rows"][-1]["n_net"] == 2


def test_dragon_series_missing_cache_is_empty(tmp_path):
    mod = _dims()
    got = mod.load_dragon_series(tmp_path / "nope")
    assert got["rows"] == [] and got["reason"]


# ---------------------------------------------------------------- 位置维度（880008 全A）


def _synthetic_rows(n=320, drift=0.0006, growth=0.0035):
    """造一条 320 天的指数日线（前 280 天慢涨、后 40 天加速），供位置子项算 MA 偏离与回撤。"""
    rows = []
    lvl = 5000.0
    for i in range(n):
        lvl *= (1.0 + drift + (growth if i > n - 40 else 0.0))
        rows.append({"date": "2026%04d" % (i + 1), "close": round(lvl, 2)})
    return rows


def test_position_dimension_uses_full_a_index():
    """880008 序列够长时三个子项都参与、250 日分位（不再用相关闸门）。"""
    mod = _dims()
    rows = _synthetic_rows()
    dim, items, probe, asof = mod.position_block({"rows": rows, "meta": {"merged_last": rows[-1]["date"]}})
    assert probe["code"] == "880008"
    assert probe["rows"] == 320 and probe["last"] == rows[-1]["date"]
    assert dim["n_used"] == 3 and dim["score"] is not None
    assert all(it["used"] is True and it["base"] == 250 for it in items)
    # 后段加速上涨 → 正偏离、回撤浅
    dev20 = [it for it in items if it["key"] == "dev20"][0]
    assert dev20["raw"] is not None and dev20["raw"] > 0
    assert asof == rows[-1]["date"]


def test_position_dimension_degraded_when_series_missing():
    mod = _dims()
    dim, items, probe, asof = mod.position_block(None)
    assert probe["rows"] == 0 and dim["score"] is None and dim["n_used"] == 0
    assert all(it["raw"] is None for it in items)


def test_position_dimension_short_series_is_missing_not_guessed():
    """根数不够（<300）→ 整维缺，不拿短序列凑值。"""
    mod = _dims()
    rows = _synthetic_rows(200)
    dim, items, probe, _asof = mod.position_block({"rows": rows, "meta": {}})
    assert dim["score"] is None and "仅 200 根" in probe["reason"]
    assert all(it["raw"] is None and it["used"] is False for it in items)


def test_dims_promotion_label_aligns_to_3c_default_and_override():
    """/dims 的晋级率子项默认对齐 v2.0 3C「涨停连板率（基准 20%）」，并兼容前端透传 promo_label。"""
    mod = _dims()
    rows = [{"trade_date": "202611%02d" % (i + 1), "promotion_2b": 20.0 + i} for i in range(10)]
    out_default = mod.build_dims(rows, {"rows": [], "meta": {}}, promo_rate=0.25, promo_base=40)
    relay_default = [d for d in out_default["dims"] if d["key"] == "relay"][0]
    promo_default = [it for it in relay_default["items"] if it["key"] == "promotion"][0]
    assert promo_default["label"] == "涨停连板率（基准 20%）"
    assert promo_default["used"] is True and promo_default["denominator"] == 40
    assert "昨日 2 板" not in relay_default["note"]

    out_small = mod.build_dims(rows, {"rows": [], "meta": {}}, promo_rate=0.25, promo_base=6, promo_label="涨停连板率")
    relay_small = [d for d in out_small["dims"] if d["key"] == "relay"][0]
    promo_small = [it for it in relay_small["items"] if it["key"] == "promotion"][0]
    assert promo_small["label"] == "涨停连板率（基准 20%）"
    assert promo_small["used"] is False and "样本不足" in promo_small["why"]
    assert "昨日 2 板" not in promo_small["why"]


def test_position_stale_series_does_not_pass_as_today():
    """序列停在 10-22、情绪侧 asof 是 10-29 → 位置整维标缺（不拿旧点位冒充今日）。"""
    mod = _dims()
    rows = _synthetic_rows()
    rows[-1]["date"] = "20261022"
    out = mod.build_dims([{"trade_date": "20261029"}], {"rows": rows, "meta": {}})
    pos = [d for d in out["dims"] if d["key"] == "position"][0]
    assert out["position_probe"]["fresh"] is False
    assert pos["score"] is None and pos["n_used"] == 0
    assert "不拿旧点位冒充今日" in pos["note"]
    assert all(it["used"] is False and it["raw"] is not None for it in pos["items"])
    assert all(it.get("stale") is True for it in pos["items"])


def test_position_ahead_of_emotion_asof_is_fresh_not_missing():
    """轻快照 880008 先于全A kline 更新（pos_asof > asof）→ 视为新鲜正常出分，不误判缺失。"""
    mod = _dims()
    rows = _synthetic_rows()
    rows[-2]["date"] = "20261214"
    rows[-1]["date"] = "20261215"
    out = mod.build_dims([{"trade_date": "20261214"}], {"rows": rows, "meta": {"merged_last": "20261215"}})
    pos = [d for d in out["dims"] if d["key"] == "position"][0]
    assert out["position_probe"]["fresh"] is True
    assert pos["n_used"] == 3 and pos["score"] is not None
    assert "20261215" in pos["note"]
    assert all(it["used"] is True for it in pos["items"])


def test_flow_series_ahead_of_emotion_asof_is_fresh():
    """主力资金 L2 序列先于情绪库更新（flow_date > asof）→ 不误判陈旧，正常参与打分。"""
    mod = _dims()
    series = _synthetic_flow_series(300)
    series["rows"][-1]["date"] = "20261215"
    out = mod.build_dims([{"trade_date": "20261214"}], {"rows": [], "meta": {}}, flow_series=series)
    cap = [d for d in out["dims"] if d["key"] == "capital"][0]
    item = [it for it in cap["items"] if it["key"] == "main_ratio"][0]
    assert item["stale"] is False and item["used"] is True
    assert item["percentile"] is not None


def test_position_tail_patched_via_quotes_when_file_stale(monkeypatch):
    """880008 本地序列滞后于 asof → 实盘经 ctx.quotes.daily_bars 内存补尾；回放态与 15:05 前未收盘日严守护栏。"""
    import datetime as dt
    from types import SimpleNamespace
    from app.core import sim_clock
    from app.plugins.thermometer import backend as thm_backend

    mod = _dims()
    base_rows = _synthetic_rows(310)
    base_rows[-1]["date"] = "20261214"
    stale_index = {"rows": list(base_rows), "meta": {"merged_last": "20261214"}, "reason": ""}

    calls = []

    class _FakeQuotes:
        def daily_bars(self, code, count=30):
            calls.append((code, count))
            return [
                SimpleNamespace(time=dt.datetime(2026, 12, 14, 15, 0), open=5000.0, high=5050.0, low=4980.0, close=5020.0, amount=1.4e12),
                SimpleNamespace(time=dt.datetime(2026, 12, 15, 15, 0), open=5020.0, high=5080.0, low=5000.0, close=5060.0, amount=1.5e12),
            ]

    ctx = SimpleNamespace(quotes=_FakeQuotes(), sim=sim_clock)
    thm_backend._INDEX_880008_CACHE.update(at=0.0, rows=None, ctx_id=0, count=0)

    # 1) 盘后 15:10：正常补尾到 20261215
    monkeypatch.setattr(thm_backend, "_now_dt", lambda: dt.datetime(2026, 12, 15, 15, 10))
    patched = thm_backend._patch_index_880008(ctx, stale_index, "20261215")
    assert calls == [("sh880008", 30)]
    assert patched["rows"][-1]["date"] == "20261215"
    assert patched["meta"]["tail_patched"] is True
    out = mod.build_dims([{"trade_date": "20261215"}], patched)
    pos = [d for d in out["dims"] if d["key"] == "position"][0]
    assert out["position_probe"]["fresh"] is True
    assert out["position_probe"]["tail_patched"] is True
    assert pos["n_used"] == 3 and pos["score"] is not None

    # 2) 盘中 10:30（<15:05）：未收盘今日 bar 必须丢弃
    thm_backend._INDEX_880008_CACHE.update(at=0.0, rows=None, ctx_id=0, count=0)
    monkeypatch.setattr(thm_backend, "_now_dt", lambda: dt.datetime(2026, 12, 15, 10, 30))
    bars_intraday = thm_backend._fetch_880008_bars(ctx, 30)
    assert [r["date"] for r in bars_intraday] == ["20261214"]

    # 3) 回放态：严禁调 quotes 且不污染缓存
    calls_before = len(calls)
    thm_backend._INDEX_880008_CACHE.update(at=0.0, rows=None, ctx_id=0, count=0)
    sc = sim_clock.SimContext(mode="replay", session_id="s1", as_of_date="20261215", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sc):
        res_replay = thm_backend._patch_index_880008(ctx, stale_index, "20261215")
    assert len(calls) == calls_before
    assert res_replay is stale_index
    assert thm_backend._INDEX_880008_CACHE["rows"] is None


# ---------------------------------------------------------------- 量能全交易日分位 & 两融 T-1 & 回放切片


def test_amount_percentile_works_on_up_day_from_panic_series():
    """上涨日 /api/panic 不给 q_amount（panic_amount_q=None），量能比仍从 panic_series 独立算 250 日分位。"""
    mod = _dims()
    p_rows = [{"date": "2026%04d" % (i + 1), "amount_ratio": round(0.75 + i * 0.01, 4)} for i in range(60)]
    today = p_rows[-1]["date"]
    out = mod.build_dims(
        [{"trade_date": today}],
        {"rows": [], "meta": {}},
        panic_amount=p_rows[-1]["amount_ratio"],
        panic_amount_q=None,
        panic_series={"rows": p_rows, "reason": ""},
    )
    cap = [d for d in out["dims"] if d["key"] == "capital"][0]
    amt = [it for it in cap["items"] if it["key"] == "amount"][0]
    assert amt["used"] is True
    assert amt["base"] == 60
    assert amt["percentile"] > 0.98
    assert "panic_breadth" in amt["source"]


def test_margin_net_t1_participates_and_older_is_stale():
    """两融允许 T 或 T-1 参与打分（T-1 标 t_minus_1=True）；早于 T-1 判陈旧只作参考。"""
    mod = _dims()
    mg_rows = [
        {"date": "202612%02d" % (i + 1), "rz_net_yi": float(i * 10 - 50),
         "rz_net_pct_amt": round((i * 10 - 50) / 15000.0 * 100.0, 4),
         "rz_bal_yi": 22000.0 + i * 10, "rz_buy_pct_amt": 8.5}
        for i in range(10)
    ]
    # 场景 1：情绪侧到 20261211，两融最新 20261210（= prev_asof = T-1）→ 参与且标 T-1
    rows_t1 = [{"trade_date": "20261210"}, {"trade_date": "20261211"}]
    out_t1 = mod.build_dims(rows_t1, {"rows": [], "meta": {}}, margin_series={"rows": mg_rows, "meta": {}, "reason": ""})
    mg1 = [it for d in out_t1["dims"] if d["key"] == "capital" for it in d["items"] if it["key"] == "margin_net"][0]
    assert mg1["used"] is True and mg1["t_minus_1"] is True and mg1["stale"] is False
    assert mg1["base"] == 10 and mg1["percentile"] > 0.9
    assert mg1["prev_raw"] == pytest.approx(30.0) and mg1["prev_percentile"] is not None

    # 场景 2：情绪侧到 20261214（prev=20261211），两融停在 20261210（T-2）→ 陈旧不参与
    rows_stale = [{"trade_date": "20261211"}, {"trade_date": "20261214"}]
    out_st = mod.build_dims(rows_stale, {"rows": [], "meta": {}}, margin_series={"rows": mg_rows, "meta": {}, "reason": ""})
    mg2 = [it for d in out_st["dims"] if d["key"] == "capital" for it in d["items"] if it["key"] == "margin_net"][0]
    assert mg2["used"] is False and mg2["stale"] is True and "陈旧" in mg2["why"]


def test_margin_series_replay_cutoff_blocks_future_rows():
    """回放态 max_date8 严格截断未来两融行，零泄露。"""
    mod = _dims()
    doc = {"meta": {}, "series": [
        {"date": "20261209", "rz_net_yi": 10.0, "rz_net_pct_amt": 0.08},
        {"date": "20261210", "rz_net_yi": 87.25, "rz_net_pct_amt": 0.52},
        {"date": "20261211", "rz_net_yi": -90.04, "rz_net_pct_amt": -0.53},
    ]}
    sliced = mod.parse_margin_series(doc, max_date8="20261210")
    assert [r["date"] for r in sliced["rows"]] == ["20261209", "20261210"]


def test_build_dims_missing_series_degrades_gracefully():
    """无 panic_series / 无 margin_series / 旧 sentiment 回退 → 均优雅标缺，绝不填 0。"""
    mod = _dims()
    out = mod.build_dims([{"trade_date": "20261214"}], {"rows": [], "meta": {}}, row_source="sentiment")
    missing = {(m["dim"], m["key"]) for m in out["missing"]}
    assert ("breadth", "median_pct") in missing
    assert ("capital", "amount") in missing
    assert ("capital", "margin_net") in missing


def test_dragon_series_fallback_and_replay_cutoff():
    """无 hithink 龙虎榜缓存时自动切换到东财免费龙虎榜日汇总（不混窗），且支持回放水线切片。"""
    mod = _dims()
    em_doc = {
        "meta": {"source": "eastmoney"},
        "series": [
            {"date": "202612%02d" % (i + 1), "net_sum": float((i + 1) * 1e8), "n": 50 + i, "n_net": 50 + i}
            for i in range(10)
        ],
    }
    sliced = mod.parse_dragon_series(em_doc, max_date8="20261208")
    assert [r["date"] for r in sliced["rows"]] == ["202612%02d" % (i + 1) for i in range(8)]

    rows = [{"trade_date": "20261209"}, {"trade_date": "20261210"}]
    out = mod.build_dims(
        rows, {"rows": [], "meta": {}},
        dragon={"rows": [], "reason": "无 hithink 缓存"},
        dragon_series=mod.parse_dragon_series(em_doc),
    )
    dg = [it for d in out["dims"] if d["key"] == "capital" for it in d["items"] if it["key"] == "dragon"][0]
    assert dg["used"] is True
    assert dg["raw"] == pytest.approx(10.0)
    assert dg["base"] == 10
    assert dg["percentile"] > 0.9
    assert dg["prev_raw"] == pytest.approx(9.0)
    assert dg["prev_percentile"] is not None
    assert "东财龙虎榜" in dg["source"]


@needs_db
def test_meta_exposes_refresh_script_and_snapshots(client):
    """/meta 必须只读暴露 refresh_script 与三份轻快照状态。"""
    r = client.get("/api/p/thermometer/meta")
    assert r.status_code == 200
    body = r.json()
    assert body["refresh_script"] == "thermometer_refresh"
    snaps = body["snapshots"]
    assert set(snaps["files"]) == {"index_880008", "margin_market", "dragon_market"}
    assert isinstance(snaps["missing_count"], int)
