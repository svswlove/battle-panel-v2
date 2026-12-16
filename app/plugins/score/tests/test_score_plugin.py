# -*- coding: utf-8 -*-
"""个股打分卡契约测试（2026-10-29）。

守的是这一轮的契约：**产物唯一源 = 打分引擎脚本，插件只读托管，且托管在插件内**。
  · 产物唯一源 = `projects/panel-v2/data/panel_v2/score/latest.json`（stock_score_engine.py 落盘）；
  · `/meta` 只做 stat + 一次解析，不重算任何分数；`/rows` 原样返回字节级内容；
  · 产物缺失 → `/rows` 503（面板显示「还没生成」），不是 500、不是空数组；
  · 插件不直连数据库（源码里不得出现 sqlite3），`data.write` 为空；
  · 拆卸 = 删插件目录 + 删 shell.js NAV 一行，core 不需要认识它。
不跑浏览器；用 TestClient 验真实运行。
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import paths  # noqa: E402
from app.core.contract import PluginContext, load_manifest  # noqa: E402
from app.plugins.score import backend as score  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]
BACKEND = PLUGIN_DIR / "backend.py"


def _score_client() -> TestClient:
    app = FastAPI()
    ctx = PluginContext(load_manifest(PLUGIN_DIR))
    app.include_router(score.register(ctx), prefix="/api/p/score")
    return TestClient(app)


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _fake_payload() -> dict:
    return {
        "meta": {
            "generated_at": "2026-10-29 22:35:07",
            "asof": "2026-10-29",
            "coverage": {
                "universe": 2,
                "scored": 2,
                "dims": {"fund": 2, "sector": 2, "trend": 1, "volprice": 1, "value": 1, "quality": 2},
                "subs": {"fund_w1": 2},
                "reweight": {"stocks_with_missing_dim": 1, "by_n_dims": {"3": 1, "6": 1},
                             "missing_dim_counts": {"trend": 1}},
            },
            "distribution": {"p10": 10.0, "p50": 50.0, "p90": 90.0},
            "grades": {"S": 1, "D": 1},
            "grade_cutoffs": [70.0, 57.0, 40.0, 28.0],
            "grade_labels": ["S", "A", "B", "C", "D"],
            "weights": {"fund": 0.3, "sector": 0.2, "trend": 0.2,
                        "volprice": 0.15, "value": 0.1, "quality": 0.05},
            "sources": {"fund": "amv_board.db"},
            "caliber": "六维加权",
        },
        "rows": [
            {"code6": "600519", "name": "贵州茅台", "score": 90.0, "grade": "S", "rank": 1,
             "score_in_sector": 88.0, "rank_in_sector": 1, "n_dims": 6,
             "sector_code": "881273.TI", "sector_name": "白酒", "dim_fund": 99.0},
            {"code6": "000001", "name": "平安银行", "score": 10.0, "grade": "D", "rank": 2,
             "score_in_sector": 9.0, "rank_in_sector": 1, "n_dims": 3,
             "sector_code": "881155.TI", "sector_name": "银行", "dim_fund": None},
        ],
    }


@pytest.fixture()
def fake_out(tmp_path, monkeypatch):
    out = tmp_path / "panel_v2"
    (out / "score").mkdir(parents=True)
    monkeypatch.setattr(paths, "OUT_DIR", out)
    return out


# ---------------------------------------------------------------- manifest / 路由


def test_manifest_loads_as_backend_only():
    m = load_manifest(PLUGIN_DIR)
    assert m.id == "score"
    assert m.enabled is True
    assert json.loads(_read(PLUGIN_DIR / "plugin.json"))["frontend"]["cards"] == []
    # 插件不写任何生产文件、不读任何白名单库；只读主线快照供 /hints_map 展示对齐
    raw = json.loads(_read(PLUGIN_DIR / "plugin.json"))
    assert raw["data"]["write"] == []
    assert raw["data"]["read"] == []
    assert raw["data"]["panel"] == ["amv_mainline_v3_latest", "amv_mainline_latest"]


def test_plugin_does_not_touch_database():
    src = _read(BACKEND)
    for bad in ("sqlite3", "psycopg", "pymysql"):
        assert bad not in src, "插件不得直连数据库（发现 %s）" % bad


def test_standalone_frontend_card_retired():
    """第三阶段：score 剥离独立隐藏前端卡，保留纯后端 API 供 selection/sector 消费。"""
    assert not (PLUGIN_DIR / "frontend.js").exists()


# ---------------------------------------------------------------- 端点


def test_meta_when_product_missing(fake_out):
    client = _score_client()
    r = client.get("/api/p/score/meta")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["available"] is False
    assert "stock_score_engine.py" in body["reason"]


def test_rows_when_product_missing_is_503(fake_out):
    client = _score_client()
    r = client.get("/api/p/score/rows")
    assert r.status_code == 503
    assert r.json()["error"] == "score product missing"


def test_meta_and_rows_passthrough(fake_out):
    payload = _fake_payload()
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    client = _score_client()

    meta = client.get("/api/p/score/meta").json()
    assert meta["available"] is True
    assert meta["asof"] == "2026-10-29"
    assert meta["n_rows"] == 2
    assert meta["coverage"]["universe"] == 2
    assert meta["grade_cutoffs"] == [70.0, 57.0, 40.0, 28.0]
    assert meta["stale"] is False

    rows = client.get("/api/p/score/rows").json()
    assert rows == payload, "后端不得改写产物（排序/筛选是前端的事）"


def test_broken_product_reports_unavailable(fake_out):
    (fake_out / "score" / "latest.json").write_text("{not json", encoding="utf-8")
    client = _score_client()
    body = client.get("/api/p/score/meta").json()
    assert body["available"] is False
    assert "解析失败" in body["reason"]


# ---------------------------------------------------------------- /map（三个列表页的取数口）


def test_map_projects_flat_fields(fake_out):
    """`/map` 只投影 score/grade/rank，字段顺序由 `fields` 显式声明（前端不靠位置猜）。"""
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(_fake_payload(), ensure_ascii=False), encoding="utf-8")
    body = _score_client().get("/api/p/score/map").json()
    assert body["ok"] is True and body["available"] is True
    assert body["fields"] == ["score", "grade", "rank"]
    assert body["asof"] == "2026-10-29"
    assert body["n"] == 2
    assert body["map"]["600519"] == [90.0, "S", 1]
    assert body["map"]["000001"] == [10.0, "D", 2]
    # 不带分项、不带板块信息（省体积；要分项走 /rows）
    assert all(len(v) == 3 for v in body["map"].values())
    assert body["tags"] == {}


def test_map_sparse_action_tags_stay_compact(fake_out):
    """v3 稀疏可行动角标 tags 透传：不改变 map 三字段契约，仅附带非空 action_tag。"""
    payload = _fake_payload()
    payload["rows"][0]["action_tag"] = "P"
    payload["rows"][1]["action_tag"] = ""
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    body = _score_client().get("/api/p/score/map").json()
    assert body["fields"] == ["score", "grade", "rank"]
    assert all(len(v) == 3 for v in body["map"].values())
    assert body["tags"] == {"600519": "P"}


def test_map_rounds_score_to_one_decimal(fake_out):
    payload = _fake_payload()
    payload["rows"][0]["score"] = 90.4567
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    body = _score_client().get("/api/p/score/map").json()
    assert body["map"]["600519"][0] == 90.5


def test_map_when_product_missing_is_200_available_false(fake_out):
    """缺产物不报错：消费方是别的插件的列表页，只该让那一列变「—」。"""
    body = _score_client().get("/api/p/score/map").json()
    assert body["ok"] is True and body["available"] is False
    assert body["map"] == {}
    assert "stock_score_engine.py" in body["reason"]


def test_map_stays_under_200kb_on_full_universe(fake_out):
    """满池 5577 只：整份响应必须 < 200KB（任务书约束；数组字段顺序为此选）。"""
    rows = []
    for i in range(5577):
        rows.append({"code6": "%06d" % (600000 + i), "name": "股%d" % i,
                     "score": 50.0 + (i % 400) / 10.0, "grade": "ABCD"[i % 4],
                     "rank": i + 1, "dim_fund": 1.0, "sector_name": "板块"})
    (fake_out / "score" / "latest.json").write_text(
        json.dumps({"meta": {"asof": "2026-10-29"}, "rows": rows}, ensure_ascii=False),
        encoding="utf-8")
    body = _score_client().get("/api/p/score/map").json()
    assert body["n"] == 5577
    size = len(json.dumps(body, ensure_ascii=False).encode("utf-8"))
    assert size < 200 * 1024, "map 体积 %d 字节超 200KB —— 字段又变宽了？" % size


def test_map_picks_up_new_product(fake_out, monkeypatch):
    """产物重跑后 `/map` 必须重新读盘（不能把旧缓存当时的新数据）。"""
    path = fake_out / "score" / "latest.json"
    path.write_text(json.dumps(_fake_payload(), ensure_ascii=False), encoding="utf-8")
    client = _score_client()
    assert client.get("/api/p/score/map").json()["n"] == 2

    payload = _fake_payload()
    payload["rows"].append({"code6": "300750", "name": "宁德时代", "score": 66.0,
                            "grade": "A", "rank": 3})
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    # 显式推 mtime（有些文件系统 mtime 精度只到秒，靠 write 自己变不够）
    stamp = datetime.now().timestamp() + 30
    os.utime(path, (stamp, stamp))
    assert client.get("/api/p/score/map").json()["n"] == 3


def test_plugin_health_ok():
    router = score.register(PluginContext(load_manifest(PLUGIN_DIR)))
    paths_set = {r.path for r in router.routes}
    assert {"/meta", "/rows", "/map", "/hints_map"}.issubset(paths_set)
    r = _score_client().get("/api/p/score/meta")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_map_v4_rows_keep_3_fields_and_allowed_sparse_tags(fake_out):
    """v4 扩展字段（zg_flags/is_dead_fish等）仅存于 /rows，/map 严守 3 字段 + 合法单字符稀疏 tags < 200KB。"""
    payload = _fake_payload()
    payload["meta"]["version"] = 4
    payload["meta"]["profile"] = "strict"
    payload["rows"][0].update({"action_tag": "X", "zg_flags": ["蜈"], "is_dead_fish": False, "is_centipede": True})
    payload["rows"][1].update({"action_tag": "", "zg_flags": ["慢"], "is_dead_fish": True, "is_centipede": False})
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    body = _score_client().get("/api/p/score/map").json()
    assert body["fields"] == ["score", "grade", "rank"]
    assert all(len(v) == 3 for v in body["map"].values())
    assert set(body["tags"].values()).issubset({"O", "X", "B", "P", "R", "S"})
    assert body["tags"] == {"600519": "X"}


# ---------------------------------------------------------------- v5 只读投影端点


def test_v5_strategy_sector_and_left_div_endpoints(fake_out):
    """v5 新增 /strategy_map、/sector_map、/left_div 只读投影且不破坏 /map 3 字段契约。"""
    payload = _fake_payload()
    payload["meta"]["version"] = 5
    payload["meta"]["v5"] = {"enabled": True, "new5_clean_use_base_only": True}
    payload["rows"][0].update({
        "wave_stage": 2,
        "mcap_yi": 689.0,
        "score_in_sector_v5": 92.4,
        "rank_in_sector_v5": 1,
        "sector_pinch": "core",
        "sector_tags": ["流畅拉升中军"],
        "strat_scores": {"B1": 91.2, "B2": 93.5, "BRICK": 89.0, "B3": 94.1, "NEEDLE": 85.0, "F14_LEFT": 79.5},
        "strat_tags": {"B1": ["拉升鱼身回调", "上方阻力薄"], "BRICK": ["拉升波鱼身"], "F14_LEFT": ["地量空头衰竭"]},
        "f14_left_signal": True,
    })
    payload["rows"][1].update({
        "wave_stage": 0,
        "mcap_yi": 25.0,
        "score_in_sector_v5": 39.9,
        "rank_in_sector_v5": 2,
        "sector_pinch": "tail",
        "sector_tags": ["后排杂毛/死鱼"],
        "strat_scores": {"B1": 45.0, "B2": 42.0, "BRICK": 44.0, "B3": 41.0, "NEEDLE": 40.0, "F14_LEFT": 61.0},
        "strat_tags": {},
        "f14_left_signal": True,
    })
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    client = _score_client()

    # /map 严守 3 字段
    mp = client.get("/api/p/score/map").json()
    assert mp["fields"] == ["score", "grade", "rank"]
    assert all(len(v) == 3 for v in mp["map"].values())

    # /strategy_map 支持中文别名与 codes 过滤
    sm_cn = client.get("/api/p/score/strategy_map?strat=砖形图").json()
    assert sm_cn["available"] is True and sm_cn["strat"] == "BRICK"
    assert sm_cn["new5_clean_use_base_only"] is True
    assert sm_cn["map"]["600519"] == [89.0, 2, ["拉升波鱼身"]]

    sm_f = client.get("/api/p/score/strategy_map?strat=B1&codes=600519").json()
    assert sm_f["n"] == 1 and list(sm_f["map"].keys()) == ["600519"]

    # /sector_map 支持 sector 过滤
    sec_m = client.get("/api/p/score/sector_map?sector=881273.TI").json()
    assert sec_m["available"] is True and sec_m["n"] == 1
    assert sec_m["map"]["600519"] == [92.4, 1, "core", ["流畅拉升中军"], 90.0, "S"]

    # /left_div 默认过滤 >=40亿 并降序
    ld = client.get("/api/p/score/left_div").json()
    assert ld["available"] is True and ld["n"] == 1
    assert ld["rows"][0]["code6"] == "600519" and ld["rows"][0]["score_left"] == 79.5

    ld_all = client.get("/api/p/score/left_div?min_mcap_yi=0").json()
    assert ld_all["n"] == 2 and [r["code6"] for r in ld_all["rows"]] == ["600519", "000001"]


def test_v5_endpoints_graceful_fallback_on_v4_product(fake_out):
    """旧版 v4 产物无 v5 字段时返回 200 + available=False，不报错。"""
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(_fake_payload(), ensure_ascii=False), encoding="utf-8"
    )
    client = _score_client()
    assert client.get("/api/p/score/strategy_map?strat=B1").json()["available"] is False
    assert client.get("/api/p/score/sector_map").json()["available"] is False
    assert client.get("/api/p/score/left_div").json()["n"] == 0


def test_v5_hints_map_endpoint_and_codes_cards(fake_out):
    """v5 /hints_map：大白话风险排雷、档位排序、codes=单票cards与缺失降级。"""
    client = _score_client()
    # 缺失产物 → 200 available=False
    miss = client.get("/api/p/score/hints_map").json()
    assert miss["ok"] is True and miss["available"] is False and miss["map"] == {}

    payload = _fake_payload()
    payload["meta"]["version"] = 5
    # 1) 核心 2波鱼身 → tier=4
    payload["rows"][0].update({
        "wave_stage": 2,
        "mcap_yi": 689.0,
        "score_in_sector_v5": 92.4,
        "rank_in_sector_v5": 1,
        "sector_pinch": "core",
        "sector_tags": ["流畅拉升中军", "上方阻力薄"],
        "strat_scores": {"B1": 91.2, "B2": 93.5},
        "strat_tags": {"B1": ["红肥绿瘦呼吸顺"]},
        "risk_flags": [],
    })
    # 2) 硬排雷红灯（假突破阴 + 低波死鱼）→ tier=0 且不给正向亮点
    payload["rows"][1].update({
        "wave_stage": 0,
        "mcap_yi": 55.0,
        "f17_yin34_locked_3d": True,
        "is_dead_fish": True,
        "risk_flags": ["突破口3/4阴量假突破", "低波死鱼"],
        "sector_pinch": "red",
        "sector_tags": ["硬排雷红灯"],
        "strat_tags": {"B1": ["上方阻力薄"]},
    })
    # 3) 第3波冲刺警示 → tier=1
    payload["rows"].append({
        "code6": "300770",
        "name": "新媒股份",
        "score": 94.5,
        "grade": "S",
        "rank": 1,
        "wave_stage": 3,
        "mcap_yi": 87.3,
        "sector_code": "881164.TI",
        "sector_name": "文化传媒",
        "score_in_sector_v5": 44.9,
        "rank_in_sector_v5": 66,
        "sector_pinch": "head",
        "sector_tags": ["妖股/冲刺防A杀"],
        "strat_scores": {"B1": 69.9},
        "strat_tags": {"B1": ["中小盘冲刺防A杀", "上方阻力薄"]},
        "risk_flags": [],
    })
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )

    # 全量拉取：不含 cards，含完整 fields
    full = client.get("/api/p/score/hints_map").json()
    assert full["ok"] is True and full["available"] is True
    assert full["n"] == 3
    assert "cards" not in full
    assert full["fields"] == [
        "tier", "wave_stage", "alerts", "highlights", "detail",
        "score", "grade", "sector_score_v5", "sector_rank_v5", "sector_pinch",
    ]
    h_core = full["map"]["600519"]
    assert h_core[0] == 4 and h_core[1] == 2 and h_core[2] == []
    assert "流畅中军" in h_core[3] and "阻力较薄" in h_core[3]

    h_bad = full["map"]["000001"]
    assert h_bad[0] == 0 and h_bad[3] == []
    assert ["bad", "假突破阴"] in h_bad[2] and ["bad", "低波死鱼"] in h_bad[2]

    h_warn = full["map"]["300770"]
    assert h_warn[0] == 1 and h_warn[1] == 3
    assert ["warn", "冲刺防A杀"] in h_warn[2]
    assert "阻力较薄" in h_warn[3]

    # 单票过滤：附带 cards 详情供 K 线弹窗使用
    one = client.get("/api/p/score/hints_map?codes=600519.SH").json()
    assert one["n"] == 1 and list(one["map"].keys()) == ["600519"]
    assert "cards" in one and one["cards"]["600519"]["sector_name"] == "白酒"
    assert one["cards"]["600519"]["strat_scores"]["B2"] == 93.5
    assert one["cards"]["600519"]["rank"] == 1

    # /map 严守 3 字段契约不受影响
    mp = client.get("/api/p/score/map").json()
    assert mp["fields"] == ["score", "grade", "rank"]
    assert all(len(v) == 3 for v in mp["map"].values())


def test_v6_hints_map_badges_and_clean_caps_preserve_contracts(fake_out):
    """v6 /hints_map：P02 出货红灯、6 项图形徽章、精纯池稀疏 clean_caps，同时严守 /map 3 字段与 10 字段契约。"""
    payload = _fake_payload()
    payload["meta"]["version"] = 6
    payload["meta"]["v6"] = {"enabled": True, "new5_p02_soft_cap_enabled": True, "new5_p02_soft_cap": 64.9}
    # 1) 干净完美图形票：无 bad，触发多项 v6 正向徽章，不进 clean_caps
    payload["rows"][0].update({
        "wave_stage": 2,
        "score": 86.0,
        "grade": "S",
        "score_clean_v6": 86.0,
        "grade_clean_v6": "S",
        "p05_b1_peak_shrink_doji": 82.0,
        "p13_brick_pattern_type": 1,
        "p14_brick_health": 82.0,
        "p15_needle_slope_wash": 70.0,
        "p03_pit_rim_hold": True,
        "p04_smoothness": 74.5,
        "p02_s5_top_green_fat": True,
        "p03_has_down_keyk_20d": True,
    })
    # 2) P02 S1 冷却锁 + 双头巨量阴：红灯置顶、抑制正向亮点、进 clean_caps（且 /map 原分不动、不进 X）
    payload["rows"][1].update({
        "wave_stage": 2,
        "score": 84.5,
        "grade": "S",
        "score_clean_v6": 64.9,
        "grade_clean_v6": "B",
        "action_tag": "",
        "p02_s1_cool_20d": True,
        "p02_days_since_s1": 7,
        "p02_s1_cool_rem": 13,
        "p02_s1_trigger_date": "2026-12-01",
        "p02_s4_double_top_yin": True,
        "p05_b1_peak_shrink_doji": 90.0,
        "p04_smoothness": 80.0,
    })
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    client = _score_client()

    full = client.get("/api/p/score/hints_map").json()
    assert full["fields"] == [
        "tier", "wave_stage", "alerts", "highlights", "detail",
        "score", "grade", "sector_score_v5", "sector_rank_v5", "sector_pinch",
    ]
    h0 = full["map"]["600519"]
    assert ["warn", "顶部绿肥红瘦"] in h0[2]
    assert ["warn", "向下关键K"] in h0[2]
    assert "B1极致地量" in h0[3]
    assert "砖形N型起跳" in h0[3]
    assert "健康砖形图" in h0[3]

    h1 = full["map"]["000001"]
    assert h1[0] == 0
    assert h1[2][0] == ["bad", "出货冷却期"]
    assert h1[2][1] == ["bad", "双头巨量阴"]
    assert h1[3] == []  # 有 bad 红灯时不展示正向亮点
    assert "2026-12-01" in h1[4] and "剩13日" in h1[4]

    # clean_caps 仅含被软封顶的 000001
    assert full["clean_caps"] == {"000001": [64.9, "B"]}

    # 单票过滤携带 cards.v6 与对应 clean_caps
    one = client.get("/api/p/score/hints_map?codes=000001.SZ").json()
    assert one["clean_caps"] == {"000001": [64.9, "B"]}
    assert one["cards"]["000001"]["v6"]["score_clean_v6"] == 64.9
    assert one["cards"]["000001"]["v6"]["p02_s1_cool_rem"] == 13

    # v7 P14 徽章阈值升档契约：78.0 不触发「健康砖形图」，80.0 精确触发
    payload_78 = json.loads(json.dumps(payload))
    payload_78["rows"][0]["p14_brick_health"] = 78.0
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload_78, ensure_ascii=False), encoding="utf-8"
    )
    h0_78 = client.get("/api/p/score/hints_map?codes=600519.SH").json()["map"]["600519"]
    assert "健康砖形图" not in h0_78[3]

    payload_80 = json.loads(json.dumps(payload))
    payload_80["rows"][0]["p14_brick_health"] = 80.0
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload_80, ensure_ascii=False), encoding="utf-8"
    )
    h0_80 = client.get("/api/p/score/hints_map?codes=600519.SH").json()["map"]["600519"]
    assert "健康砖形图" in h0_80[3]

    # /map 严守 3 字段契约、原分 84.5 不变、无 P02 注入 X
    mp = client.get("/api/p/score/map").json()
    assert mp["fields"] == ["score", "grade", "rank"]
    assert mp["map"]["000001"][0] == 84.5 and mp["map"]["000001"][1] == "S"
    assert "000001" not in mp["tags"]


def test_hints_map_mainline_v3_primary_vs_best_and_v2_fallback(fake_out, tmp_path, monkeypatch):
    """单票 /hints_map?codes= 优先读 v3 主线快照，严格区分主属行业与最强关联主线，并支持 v2/缺失降级。"""
    payload = _fake_payload()
    payload["rows"] = [
        {
            "code6": "000158", "name": "常山北明", "score": 28.7, "grade": "D", "rank": 5111,
            "sector_code": "881271.TI", "sector_name": "IT服务",
            "mainline_grade": "S", "best_ml_code": "885942.TI",
            "score_in_sector_v5": 0.0, "rank_in_sector_v5": 108, "sector_pinch": "red",
        },
        {
            "code6": "000568", "name": "泸州老窖", "score": 72.0, "grade": "A", "rank": 120,
            "sector_code": "881273.TI", "sector_name": "白酒",
            "mainline_grade": "S", "best_ml_code": "885001.TI",
            "score_in_sector_v5": 80.5, "rank_in_sector_v5": 2, "sector_pinch": "core",
        },
    ]
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8",
    )

    v3_doc = {
        "meta": {"asof": "2026-12-11", "v3_engine_version": "ml_v3_prod_1.0"},
        "by_code": {
            "881271.TI": {"code": "881271.TI", "name": "IT服务", "level": "L2", "grade": "B", "label": "观察"},
            "885942.TI": {"code": "885942.TI", "name": "数据安全", "level": "CONCEPT", "grade": "B", "label": "观察"},
            "881273.TI": {"code": "881273.TI", "name": "白酒", "level": "L2", "grade": "D", "label": ""},
            "885001.TI": {"code": "885001.TI", "name": "啤酒概念", "level": "CONCEPT", "grade": "S", "label": "拥挤"},
        },
        "stock_summary": {
            "000158": {
                "primary_sector_code": "881271.TI", "primary_sector_name": "IT服务",
                "primary_grade": "B", "primary_label": "观察",
                "best_ml_code": "885942.TI", "best_ml_name": "数据安全",
                "best_ml_level": "CONCEPT", "best_ml_grade": "B", "best_ml_label": "观察",
            },
            "000568": {
                "primary_sector_code": "881273.TI", "primary_sector_name": "白酒",
                "primary_grade": "D", "primary_label": "",
                "best_ml_code": "885001.TI", "best_ml_name": "啤酒概念",
                "best_ml_level": "CONCEPT", "best_ml_grade": "S", "best_ml_label": "拥挤",
            },
        },
    }
    v2_doc = {
        "meta": {"asof": "2026-12-11"},
        "by_code": {
            "881271.TI": {"code": "881271.TI", "name": "IT服务", "level": "L2", "grade": "A", "label": "回调"},
            "885942.TI": {"code": "885942.TI", "name": "数据安全", "level": "CONCEPT", "grade": "S", "label": "主升"},
        },
        "stock_summary": {
            "000158": {
                "primary_sector_code": "881271.TI", "primary_sector_name": "IT服务",
                "primary_grade": "A", "primary_label": "回调",
                "best_ml_code": "885942.TI", "best_ml_name": "数据安全",
                "best_ml_level": "CONCEPT", "best_ml_grade": "S", "best_ml_label": "主升",
            },
        },
    }

    p_v3 = tmp_path / "amv_mainline_v3_latest.json"
    p_v2 = tmp_path / "amv_mainline_latest.json"
    p_v3.write_text(json.dumps(v3_doc, ensure_ascii=False), encoding="utf-8")
    p_v2.write_text(json.dumps(v2_doc, ensure_ascii=False), encoding="utf-8")

    panel_map = dict(paths.READABLE_PANEL)
    panel_map["amv_mainline_v3_latest"] = p_v3
    panel_map["amv_mainline_latest"] = p_v2
    monkeypatch.setattr(paths, "READABLE_PANEL", panel_map)

    client = _score_client()

    # 1) v3 优先：常山北明主属 IT服务=B、数据安全=B；泸州老窖主属 白酒=D、啤酒概念=S
    res = client.get("/api/p/score/hints_map?codes=000158.SZ,000568.SZ").json()
    c158 = res["cards"]["000158"]
    assert c158["sector_name"] == "IT服务"
    assert c158["mainline_grade"] == "B"
    assert c158["sector_mainline_grade"] == "B"
    assert c158["best_mainline_name"] == "数据安全"
    assert c158["best_mainline_grade"] == "B"
    assert c158["mainline_ver"] == "v3"

    c568 = res["cards"]["000568"]
    assert c568["sector_name"] == "白酒"
    assert c568["mainline_grade"] == "D"
    assert c568["sector_mainline_grade"] == "D"
    assert c568["best_mainline_name"] == "啤酒概念"
    assert c568["best_mainline_grade"] == "S"
    assert c568["mainline_ver"] == "v3"

    # 2) v3 缺失 → 回退 v2（IT服务=A、数据安全=S）
    p_v3.unlink()
    res_v2 = client.get("/api/p/score/hints_map?codes=000158.SZ").json()
    c158_v2 = res_v2["cards"]["000158"]
    assert c158_v2["mainline_ver"] == "v2"
    assert c158_v2["sector_mainline_grade"] == "A"
    assert c158_v2["mainline_grade"] == "A"
    assert c158_v2["best_mainline_grade"] == "S"

    # 3) v3/v2 均缺失 → 安全降级回 latest.json 原字段，且 /map 与 hints_map["map"] 契约不变
    p_v2.unlink()
    res_fb = client.get("/api/p/score/hints_map?codes=000158.SZ").json()
    assert res_fb["cards"]["000158"]["mainline_grade"] == "S"
    assert len(res_fb["map"]["000158"]) == 10
    mp = client.get("/api/p/score/map").json()
    assert mp["fields"] == ["score", "grade", "rank"]
    assert mp["map"]["000158"] == [28.7, "D", 5111]


# ---------------------------------------------------------------- Stock-DNA R3 只读透传


def test_dna_meta_and_hints_map_passthrough_and_map_invariance(fake_out):
    """Stock-DNA R3：/meta 透传 dna 摘要，/hints_map 追加独立恶庄/恶庄警惕与 card.dna，绝不把高波板块标 bad，严守 /map 3 字段。"""
    payload = _fake_payload()
    payload["meta"]["dna"] = {
        "ver": "r3_v1",
        "n_valid": 3,
        "high_risk_ge90": 1,
        "warn_80_90": 1,
        "high_vol_sec_ge80": 1,
        "drift_alarm_count": 1,
        "events_stocks": 2,
    }
    # 1) 高波板块但低恶庄毒性：绝不标 bad/warn，保留正向亮点与 card.dna.sec_vol_badge
    payload["rows"][0].update({
        "wave_stage": 2,
        "sector_pinch": "core",
        "sector_tags": ["流畅拉升中军"],
        "dna_r3_tox": 0.3215,
        "dna_r1_pct": 0.31,
        "dna_r2_pct": 0.333,
        "dna_r3_score": 67.8,
        "dna_badge": "",
        "sec_vol_pct": 0.9123,
        "sec_vol_badge": "高波板块",
        "dna_idio_akill_120": 0,
        "dna_victim_akill_120": 2,
        "dna_idio_fbrk_250": 0,
        "dna_drift_alarm": False,
        "dna_ver": "r3_v1",
    })
    # 2) P02 S1 + 独立恶庄 >=0.90：独立恶庄排在 P02 之后，tier=0，抑制正向亮点，附 card.dna
    payload["rows"][1].update({
        "score": 82.0,
        "grade": "A",
        "rank": 2,
        "p02_s1_cool_20d": True,
        "p02_s1_cool_rem": 10,
        "p02_s1_trigger_date": "2026-12-02",
        "dna_r3_tox": 0.9345,
        "dna_r1_pct": 0.95,
        "dna_r2_pct": 0.919,
        "dna_r3_score": 6.6,
        "dna_badge": "独立恶庄高危",
        "sec_vol_pct": 0.45,
        "sec_vol_badge": "",
        "dna_idio_akill_120": 3,
        "dna_victim_akill_120": 1,
        "dna_idio_fbrk_250": 4,
        "dna_drift_alarm": True,
        "dna_ver": "r3_v1",
    })
    # 3) 恶庄警惕 [0.80, 0.90)：warn 档位，tier=1
    payload["rows"].append({
        "code6": "300750",
        "name": "宁德时代",
        "score": 76.5,
        "grade": "A",
        "rank": 3,
        "sector_code": "881281.TI",
        "sector_name": "电池",
        "dna_r3_tox": 0.842,
        "dna_r1_pct": 0.83,
        "dna_r2_pct": 0.854,
        "dna_r3_score": 15.8,
        "dna_badge": "恶庄警惕",
        "sec_vol_pct": 0.62,
        "sec_vol_badge": "",
        "dna_idio_akill_120": 1,
        "dna_victim_akill_120": 0,
        "dna_idio_fbrk_250": 2,
        "dna_drift_alarm": False,
        "dna_ver": "r3_v1",
    })
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8",
    )
    client = _score_client()

    # /meta 透传 dna 摘要
    meta = client.get("/api/p/score/meta").json()
    assert meta["dna"] == payload["meta"]["dna"]

    # /map 严守 3 字段不变性
    mp = client.get("/api/p/score/map").json()
    assert mp["fields"] == ["score", "grade", "rank"]
    assert all(len(v) == 3 for v in mp["map"].values())
    assert mp["map"]["600519"] == [90.0, "S", 1]
    assert mp["map"]["000001"] == [82.0, "A", 2]

    # /hints_map 严守 10 字段契约
    hm = client.get("/api/p/score/hints_map?codes=600519,000001,300750").json()
    assert hm["fields"] == [
        "tier", "wave_stage", "alerts", "highlights", "detail",
        "score", "grade", "sector_score_v5", "sector_rank_v5", "sector_pinch",
    ]
    # 600519: 高波板块绝不标 bad/warn
    h_hi_vol = hm["map"]["600519"]
    assert h_hi_vol[0] == 4
    assert h_hi_vol[2] == []
    assert "流畅中军" in h_hi_vol[3]
    c_hi_vol = hm["cards"]["600519"]["dna"]
    assert c_hi_vol["sec_vol_badge"] == "高波板块"
    assert c_hi_vol["r3_tox"] == 0.3215 and c_hi_vol["r3_score"] == 67.8

    # 000001: P02 在前、独立恶庄在后
    h_bad = hm["map"]["000001"]
    assert h_bad[0] == 0
    assert h_bad[2][0] == ["bad", "出货冷却期"]
    assert h_bad[2][1] == ["bad", "独立恶庄"]
    assert h_bad[3] == []
    c_bad = hm["cards"]["000001"]["dna"]
    assert c_bad == {
        "r3_tox": 0.9345,
        "r3_score": 6.6,
        "r1_pct": 0.95,
        "r2_pct": 0.919,
        "badge": "独立恶庄高危",
        "sec_vol_pct": 0.45,
        "sec_vol_badge": "",
        "idio_akill_120": 3,
        "victim_akill_120": 1,
        "idio_fbrk_250": 4,
        "drift_alarm": True,
        "ver": "r3_v1",
    }

    # 300750: 恶庄警惕 warn
    h_warn = hm["map"]["300750"]
    assert h_warn[0] == 1
    assert ["warn", "恶庄警惕"] in h_warn[2]
    assert hm["cards"]["300750"]["dna"]["badge"] == "恶庄警惕"


def test_dna_missing_backward_compat(fake_out):
    """旧版产物不含任何 DNA 字段时，/meta 返回 dna=None，/hints_map 与 /map 正常降级无异常。"""
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(_fake_payload(), ensure_ascii=False), encoding="utf-8",
    )
    client = _score_client()

    meta = client.get("/api/p/score/meta").json()
    assert meta["available"] is True
    assert meta["dna"] is None

    hm = client.get("/api/p/score/hints_map?codes=600519").json()
    assert hm["available"] is True
    assert "dna" not in hm["cards"]["600519"]
    assert hm["map"]["600519"][2] == []


def test_ortho_v7_shadow_and_mainline_grades_in_hints_map(fake_out):
    """v7 影子列与主线等级以只增不改方式透出在 /hints_map，绝不破坏 /map 3 字段与 HINTS_MAP_FIELDS 10 字段契约。"""
    payload = _fake_payload()
    payload["rows"][0].update({
        "mainline_grade": "S",
        "score_ortho_v7": 82.34,
        "grade_ortho_v7": "S",
        "dim_ywl_bull_gated": 76.2,
        "dim_amv_cs_ols20_mcap": 84.1,
        "dim_calm_v7_mcap": 81.9,
    })
    payload["rows"][1].update({
        "mainline_grade": "D",
        "score_ortho_v7": 41.22,
        "grade_ortho_v7": "C",
    })
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8",
    )
    client = _score_client()

    mp = client.get("/api/p/score/map").json()
    assert mp["fields"] == ["score", "grade", "rank"]
    assert all(len(v) == 3 for v in mp["map"].values())

    hm_all = client.get("/api/p/score/hints_map").json()
    assert len(hm_all["fields"]) == 10
    assert hm_all["v7_shadow"] == {"600519": [82.3, "S"], "000001": [41.2, "C"]}
    assert hm_all["mainline_grades"] == {"600519": "S"}

    hm_one = client.get("/api/p/score/hints_map?codes=600519").json()
    assert hm_one["v7_shadow"] == {"600519": [82.3, "S"]}
    assert hm_one["mainline_grades"] == {"600519": "S"}
    assert hm_one["cards"]["600519"]["ortho_v7"] == {
        "score": 82.3, "grade": "S", "d_bull": 76.2, "d_amv": 84.1, "d_calm": 81.9,
    }


def test_p02_s2_s3_s1_fallback_and_v1_warn_in_hints_map(fake_out):
    """P02 S2 硬红(次高点巨阴)、S3 橙警(阶梯放量跌)、S1 15日兜底与 V1巨阴未复降级 warn 回归测试。"""
    payload = _fake_payload()
    payload["rows"][0].update({
        "p02_s1_cool_20d": True,
        "p02_days_since_s1": 5,
        "p02_s1_cool_rem": None,
        "p02_s2_cool_10d": True,
        "p02_hard_red": True,
    })
    payload["rows"][1].update({
        "score": 72.0,
        "grade": "A",
        "sector_pinch": "core",
        "sector_tags": ["流畅拉升中军"],
        "above_lt": True,
        "dim_ywl_trend": 100.0,
        "p02_s3_step_down": True,
        "p02_hard_red": False,
        "risk_flags": ["V1巨阴未复"],
    })
    (fake_out / "score" / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8",
    )
    client = _score_client()
    hm = client.get("/api/p/score/hints_map").json()["map"]
    e0 = hm["600519"]
    assert e0[0] == 0
    assert ["bad", "出货冷却期"] in e0[2]
    assert ["bad", "次高点巨阴"] in e0[2]
    assert "剩10日" in e0[4]

    e1 = hm["000001"]
    assert e1[0] == 1  # warn tier, NOT bad (0)
    assert ["warn", "巨阴未复"] in e1[2]
    assert ["warn", "阶梯放量跌"] in e1[2]
    assert "流畅中军" in e1[3]


