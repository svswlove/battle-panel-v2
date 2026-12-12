# -*- coding: utf-8 -*-
"""event 插件后端契约与口径测试（事件页，2026-11-21）。

覆盖：
  · manifest 合法性：只读（data.text=event_ledger、data.write 为空）、卡 id/order/slot
  · 节点排序与间隔：日精度直接相减；月精度按当月 1 日归一 + `gap_approx` 置真
  · 「距今 N 天」用 Asia/Shanghai 的今天现场算（不取台账 `_meta.录入日期`）
  · 安静 >90 天的事件沉底 + quiet 标记
  · 坏文件只进 warnings，其余台账照常出；目录缺失 → 503
  · 真实台账目录：5 条事件全部可读，光模块那条的 5 个节点与研报一致（验收 §1/§2）
"""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import paths  # noqa: E402
from app.core.contract import validate_manifest  # noqa: E402
from app.plugins.event import backend  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]
TODAY = backend._today()


def _ledger(eid, name, nodes, status="发酵中", last=None, start=None, conclusion="结论"):
    return {
        "id": eid,
        "名称": name,
        "主题": "测试主题",
        "关联标的": [{"code": "300308", "name": "中际旭创", "角色": "被测"}],
        "起始日": start or nodes[0]["date"],
        "最近进展日": last or nodes[-1]["date"],
        "状态": status,
        "一句话结论": conclusion,
        "节点": nodes,
    }


def _node(d, title="节点", kind="政策", **kw):
    node = {"date": d, "类型": kind, "标题": title, "事实": "事实", "影响": "利空", "来源": "来源"}
    node.update(kw)
    return node


def _iso(offset):
    return (TODAY - timedelta(days=offset)).isoformat()


class FakeCtx:
    def __init__(self, root):
        self.root = root

    def text_dir(self, name):
        assert name == "event_ledger"
        return self.root


def _client(root):
    app = FastAPI()
    app.include_router(backend.register(FakeCtx(root)), prefix="/api/p/event")
    return TestClient(app)


def _write(root: Path, name: str, doc) -> None:
    (root / name).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- manifest

def test_manifest_read_only():
    m = validate_manifest(json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8")),
                          PLUGIN_DIR)
    assert m.id == "event"
    assert m.text_read == ("event_ledger",)
    assert m.data_write == ()
    assert m.panel_read == () and m.json_read == () and m.lib_read == ()
    assert m.quotes_read is False
    assert m.backend.mount == "plugin"
    card = m.frontend.cards[0]
    assert (card.id, card.slot, card.order) == ("event.main", "main", 17)


def test_text_dir_whitelisted_in_core():
    p = paths.text_dir("event_ledger")
    assert p is not None
    assert p.parent.name == "夏天-activity" and p.name == "事件台账"


# ---------------------------------------------------------------- 间隔 / 月精度


def test_gap_days_and_month_precision(tmp_path):
    nodes = [
        _node("2026-03-23"),
        _node("2026-06", date_precision="month"),
        _node("2026-06-27"),
        _node("2026-07-22", kind="产业"),
    ]
    _write(tmp_path, "ev.json", _ledger("ev", "测试事件", nodes, last="2026-07-22"))
    d = _client(tmp_path).get("/api/p/event/data").json()
    ev = d["events"][0]
    assert [n["date"] for n in ev["nodes"]] == ["2026-03-23", "2026-06", "2026-06-27", "2026-07-22"]
    assert [n["gap_days"] for n in ev["nodes"]] == [None, 70, 26, 25]
    # 跨到月精度节点前后两段都是近似值（月节点本身是区间，两端都得算约）
    assert [n["gap_approx"] for n in ev["nodes"]] == [False, True, True, False]
    assert ev["nodes"][1]["precision"] == "month"
    assert ev["nodes"][1]["date_iso"] == "2026-06-01"
    # 跨度按归一后的日期相减（2026-03-23 → 2026-07-22）
    assert ev["span_days"] == (date(2026, 7, 22) - date(2026, 3, 23)).days


def test_node_order_is_stable_within_same_day(tmp_path):
    # 月精度 2026-06 与 2026-06-01 同一天：月精度节点排前面（先粗后细）
    nodes = [_node("2026-06-01"), _node("2026-06", date_precision="month")]
    _write(tmp_path, "ev.json", _ledger("ev", "同日", nodes, last="2026-06-01"))
    ev = _client(tmp_path).get("/api/p/event/data").json()["events"][0]
    assert [n["precision"] for n in ev["nodes"]] == ["month", "day"]
    assert [n["gap_days"] for n in ev["nodes"]] == [None, 0]


# ---------------------------------------------------------------- 距今 / 排序


def test_days_ago_uses_today_not_meta(tmp_path):
    nodes = [_node(_iso(3)), _node(_iso(1))]
    doc = _ledger("ev", "活跃", nodes, last=_iso(1))
    doc["_meta"] = {"录入日期": "2000-01-01"}
    _write(tmp_path, "ev.json", doc)
    d = _client(tmp_path).get("/api/p/event/data").json()
    assert d["today"] == TODAY.isoformat()
    assert d["events"][0]["days_ago"] == 1
    assert d["events"][0]["quiet"] is False


def test_quiet_events_sink_and_flag(tmp_path):
    active = _ledger("a", "最近的", [_node(_iso(1))], last=_iso(1))
    quiet = _ledger("q", "安静的", [_node(_iso(120))], status="已消退", last=_iso(120))
    _write(tmp_path, "a.json", active)
    _write(tmp_path, "q.json", quiet)
    d = _client(tmp_path).get("/api/p/event/data").json()
    assert [e["id"] for e in d["events"]] == ["a", "q"]
    assert d["events"][0]["quiet"] is False
    assert d["events"][1]["quiet"] is True
    assert d["events"][1]["days_ago"] > backend.QUIET_DAYS
    assert d["quiet_count"] == 1
    # 边界：恰好 90 天不算安静（「超过 90 天」才沉底）
    assert backend.QUIET_DAYS == 90


def test_sort_by_last_date_desc(tmp_path):
    _write(tmp_path, "old.json", _ledger("old", "旧", [_node(_iso(40))], last=_iso(40)))
    _write(tmp_path, "new.json", _ledger("new", "新", [_node(_iso(2))], last=_iso(2)))
    _write(tmp_path, "mid.json", _ledger("mid", "中", [_node(_iso(20))], last=_iso(20)))
    d = _client(tmp_path).get("/api/p/event/data").json()
    assert [e["id"] for e in d["events"]] == ["new", "mid", "old"]


# ---------------------------------------------------------------- 容错


def test_broken_file_only_warns(tmp_path):
    _write(tmp_path, "good.json", _ledger("good", "好", [_node(_iso(1))], last=_iso(1)))
    (tmp_path / "bad.json").write_text("{ not json", encoding="utf-8")
    _write(tmp_path, "nodate.json", {"id": "nodate", "名称": "没日期", "节点": [{"标题": "x"}]})
    d = _client(tmp_path).get("/api/p/event/data").json()
    assert [e["id"] for e in d["events"]] == ["good"]
    joined = " / ".join(d["warnings"])
    assert "bad.json" in joined and "nodate.json" in joined


def test_missing_dir_is_503(tmp_path):
    c = _client(tmp_path / "nope")
    r = c.get("/api/p/event/data")
    assert r.status_code == 503
    assert "事件台账不可用" in r.json()["detail"]


def test_unknown_enum_values_are_kept_with_warning(tmp_path):
    nodes = [_node(_iso(5), kind="黑天鹅")]
    doc = _ledger("x", "怪值", nodes, status="未知态", last=_iso(5))
    _write(tmp_path, "x.json", doc)
    d = _client(tmp_path).get("/api/p/event/data").json()
    ev = d["events"][0]
    assert ev["status"] == "未知态" and ev["nodes"][0]["type"] == "黑天鹅"
    assert len(d["warnings"]) == 2


# ---------------------------------------------------------------- 真实台账（验收 §1/§2）


def test_real_ledgers_all_listed():
    root = paths.text_dir("event_ledger")
    if root is None or not root.is_dir():
        return  # 独立部署无此目录：跳过（此用例守的是本机台账契约）
    d = backend.load_events(root)
    ids = [e["id"] for e in d["events"]]
    assert set(ids) >= {"guangmokuai_fcc", "xitu_export_control", "cunchu_dram_supercycle",
                        "wuli_ai", "boli_jiban", "liangzi_anquan", "daxiaofei_kuoneixu"}
    assert d["warnings"] == []
    assert all(e.get("concept_slug") for e in d["events"])


def test_real_guangmokuai_nodes_match_report():
    """光模块 5 个节点：日期与间隔可手工复核（研报 §一 时间线表）。"""
    root = paths.text_dir("event_ledger")
    if root is None or not root.is_dir():
        return
    d = backend.load_events(root)
    ev = next(e for e in d["events"] if e["id"] == "guangmokuai_fcc")
    assert [n["date"] for n in ev["nodes"]] == [
        "2026-03-23", "2026-06", "2026-06-27", "2026-07-22", "2026-08-04"]
    assert [n["gap_days"] for n in ev["nodes"]] == [None, 70, 26, 25, 13]
    assert ev["span_days"] == 134
    assert ev["days_ago"] == (TODAY - date(2026, 8, 4)).days
    assert ev["quiet"] is True
    # 月精度节点必须标出来（页面据此显示「约」）
    assert ev["nodes"][1]["gap_approx"] is True
    # 结构上必须是最后一条（安静沉底）
    assert d["events"][-1]["id"] == "guangmokuai_fcc"
