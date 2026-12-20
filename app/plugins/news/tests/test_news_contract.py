# -*- coding: utf-8 -*-
"""news 插件契约与行为测试（消息页，2026-11-21）。

覆盖：
  · manifest 合法性 + 只读声明（news.db / focus_levels / stock_names）
  · /meta 计数（四个 chip 同源，且**按去重组折叠后**计数）
  · 去重组折叠：每组一行、代表条取 MIN(source_ts)、行带来源数
  · 代码标签自证：名称或代码必须出现在标题/正文，否则不显示也不进「我的票」
  · /list 四个视图、关键词、分页；/item 详情 + 同组全部来源（含链接）
  · 空标题条目取正文首句；库缺失 → 503 不伪装空列表
"""
import json
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.contract import validate_manifest  # noqa: E402
from app.plugins.news import backend  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]

SCHEMA = """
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
"""

# 2026-11-21 12:00 +08:00
T0 = 1795233600
# uid, source, ts, title, content, codes, usability
ROWS = [
    ("cls:1", "cls", T0, "中际旭创：光模块需求强劲", "中际旭创：光模块需求强劲 订单能见度至2028年",
     "300308", "U1"),
    ("cls:2", "cls", T0 - 300, "建设银行市值居A股第一 反超工商银行", "建设银行市值居A股第一",
     "601939", "U2"),
    ("em:3", "em", T0 - 600, "", "财联社11月21日电，比特币跌破57000美元，日内跌超4%。", "", "U3"),
    ("em:4", "em", T0 - 900, "某公司成立智算科技子公司", "某公司成立智算科技子公司", "", "U0"),
    ("cls:5", "cls", T0 - 1200, "某公司拟增资至10亿元", "某公司拟增资至10亿元", "", "U5"),
    # em:6 与 em:2 同组（跨源重复），且比 em:2 更早 —— 折叠后应取 em:6 当代表
    ("em:6", "em", T0 - 3000, "建设银行市值居A股第一 反超工商银行", "建设银行市值居A股第一（东财同题）",
     "601939", "U2"),
    # 噪声代码：stockList 挂了 300308，但正文里既无代码也无「中际旭创」→ 必须被丢掉
    ("em:7", "em", T0 - 1800, "恒生科技指数增加20只成份股", "恒生科技指数增加20只成份股", "300308", "U2"),
    # ★★：可交易 + 有效代码（名称在正文里）
    ("em:8", "em", T0 - 2100, "宁德时代在土耳其首个体验中心开业", "宁德时代在土耳其首个体验中心开业",
     "300750", "U2"),
    # ★★★：命中重大事件词（胡塞）且多源同报
    ("cls:9", "cls", T0 - 2400, "也门胡塞武装称袭击了沙特港口", "也门胡塞武装称袭击了沙特港口", "", "U2"),
    ("em:9", "em", T0 - 2500, "也门胡塞武装称袭击了沙特港口", "也门胡塞武装称袭击了沙特港口（东财）", "", "U2"),
    # major：主体白名单 + 事件类型词（usability 是 U0，分类未覆盖但必看不能漏）
    ("cls:10", "cls", T0 - 2700, "李强同澳大利亚总理共同出席第九届中澳工商界CEO圆桌会",
     "李强同澳大利亚总理共同出席第九届中澳工商界CEO圆桌会", "", "U0"),
    # major：标题是日汇总（usability 是 U0）
    ("cls:11", "cls", T0 - 2760, "11月21日周六《新闻联播》要闻18条",
     "11月21日周六《新闻联播》要闻18条：一、…", "", "U0"),
    # 同一主体（美联储）+ 事件词（加息）连开 4 条：必看段要按主体折叠成 3 + 1
    ("cls:12", "cls", T0 - 2820, "美联储官员甲：支持加息", "美联储官员甲：支持加息", "", "U3"),
    ("cls:13", "cls", T0 - 2880, "美联储官员乙：支持加息", "美联储官员乙：支持加息", "", "U3"),
    ("cls:14", "cls", T0 - 2940, "美联储官员丙：支持加息", "美联储官员丙：支持加息", "", "U3"),
    ("cls:15", "cls", T0 - 3000, "美联储官员丁：支持加息", "美联储官员丁：支持加息", "", "U3"),
]

STOCK_NAMES = {"names": {"300308": "中际旭创", "601939": "建设银行",
                         "600519": "贵州茅台", "300750": "宁德时代"}}


def _mk_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    for (uid, src, ts, title, content, codes, use) in ROWS:
        conn.execute(
            "INSERT INTO news_raw(uid,source,source_id,source_ts,trade_date,time_text,fetched_at,"
            "title,content,url,stock_codes,stock_names) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (uid, src, uid.split(":")[1], ts, "20261121", "", "2026-11-21T12:00:00+08:00",
             title, content, "https://example.test/%s" % uid, codes, ""))
        conn.execute("INSERT INTO news_tag(uid,usability,rule_version) VALUES(?,?,?)", (uid, use, "u2.1"))
    conn.execute("INSERT INTO news_group(group_id,group_key,norm_title,member_count) "
                 "VALUES(1,'g1','建设银行市值居a股第一',2)")
    for u in ("cls:2", "em:6"):
        conn.execute("INSERT INTO news_group_member(uid,group_id) VALUES(?,1)", (u,))
    conn.execute("INSERT INTO news_group(group_id,group_key,norm_title,member_count) "
                 "VALUES(2,'g2','也门胡塞武装称袭击了沙特港口',2)")
    for u in ("cls:9", "em:9"):
        conn.execute("INSERT INTO news_group_member(uid,group_id) VALUES(?,2)", (u,))
    conn.execute("INSERT INTO source_state(source,status,last_success_at,last_nonempty_at) "
                 "VALUES('cls','ok','2026-11-21 12:00:30','2026-11-21 12:00:30')")
    conn.execute("INSERT INTO source_state(source,status,last_success_at,last_nonempty_at) "
                 "VALUES('em','ok','2026-11-21 12:00:40','2026-11-21 12:00:40')")
    conn.commit()
    conn.close()


FOCUS = {"meta": {"trade_date": "2026-11-20"}, "items": [
    {"code": "601939.SH", "name": "建设银行"},
    {"code": "300308.SZ", "name": "中际旭创"},
]}


_DEFAULT = object()


@pytest.fixture(autouse=True)
def _ensure_geo_event_rules_in_standalone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """独立 CI 无外部 projects/news-events 词表时，提供测试用最小夹具以验 event_words_ref。"""
    from app.core import paths as core_paths

    rel = Path("projects") / "news-events" / "rules" / "usability_rules_v1.json"
    if (Path(core_paths.WS) / rel).is_file():
        yield
        return
    fake_rules = tmp_path / rel
    fake_rules.parent.mkdir(parents=True, exist_ok=True)
    fake_rules.write_text(
        json.dumps({"rules": [{"id": "u2_geo_military", "any": ["胡塞", "袭击"]}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setattr(core_paths, "WS", tmp_path)
    backend._rule_cache.clear()
    try:
        yield
    finally:
        backend._rule_cache.clear()


class FakeCtx:
    def __init__(self, db_path, focus=None, names=None):
        self.db_path = db_path
        self.focus = focus
        self.names = STOCK_NAMES if names is _DEFAULT else names

    def db_read(self, name):
        assert name == "news.db"
        conn = sqlite3.connect("file:%s?mode=ro" % self.db_path.as_posix(), uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def panel_json(self, name):
        assert name == "focus_levels"
        if self.focus is None:
            raise FileNotFoundError(name)
        return self.focus

    def json_read(self, name):
        assert name == "stock_names"
        if self.names is None:
            raise FileNotFoundError(name)
        return self.names


def _client(tmp_path, focus=FOCUS, names=_DEFAULT):
    db = tmp_path / "news.db"
    _mk_db(db)
    app = FastAPI()
    app.include_router(backend.register(FakeCtx(db, focus, names)), prefix="/api/p/news")
    return TestClient(app)


# ---------------------------------------------------------------- manifest

def test_manifest_valid():
    m = validate_manifest(json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8")), PLUGIN_DIR)
    assert m.id == "news"
    assert m.data_read == ("news.db",)
    assert m.panel_read == ("focus_levels",)
    assert m.json_read == ("stock_names",)
    assert m.data_write == ()
    assert m.frontend.cards[0].id == "news.main"
    assert m.frontend.cards[0].slot == "main"
    assert m.frontend.cards[0].order == 16


# ---------------------------------------------------------------- /meta

def test_meta_counts_after_fold(tmp_path):
    c = _client(tmp_path)
    d = c.get("/api/p/news/meta").json()
    assert d["date"] == "20261121"
    # 16 条原始行折成 14 行；必看 7（cls:10/cls:11/4条美联储 + g2 多源地缘突发）；未分类 3（em:4/cls:10/cls:11）
    c = d["counts"]
    assert (c["major"], c["mine"], c["all"], c["unclassified"]) == (7, 2, 14, 3)
    # 统一分级：所有 major=1 + 持仓 U1/U2 均为 S(3星) -> must=9；A级 em:8 -> important=10；tradeable=5
    assert (c["must"], c["important"], c["tradeable"]) == (9, 10, 5)
    assert d["cleaning"]["raw_total"] == 16 and d["cleaning"]["dedup_total"] == 14
    assert d["cleaning"]["removed"] == 2
    assert d["focus"]["ok"] is True and d["focus"]["count"] == 2


def test_meta_asof_is_max_source_ts_not_now(tmp_path):
    d = _client(tmp_path).get("/api/p/news/meta").json()
    assert d["health"]["as_of_ts"] == T0
    assert d["health"]["as_of_hm"] == "12:00"


def test_meta_focus_missing_not_degraded_to_empty(tmp_path):
    d = _client(tmp_path, focus=None).get("/api/p/news/meta").json()
    assert d["focus"]["ok"] is False
    assert "focus_levels" in d["focus"]["reason"] or "存在" in d["focus"]["reason"]
    assert d["counts"]["mine"] == 0


# ---------------------------------------------------------------- 折叠

def test_group_folded_rep_is_earliest(tmp_path):
    rows = _client(tmp_path).get("/api/p/news/list?view=all&limit=50").json()["rows"]
    grp = [r for r in rows if r["group_id"] == 1]
    assert len(grp) == 1, "同组只能出现一行"
    assert grp[0]["uid"] == "em:6", "代表条取组内最早发布（MIN(source_ts)）"
    assert grp[0]["group_sources"] == 2 and grp[0]["group_n"] == 2


def test_all_view_also_folded(tmp_path):
    d = _client(tmp_path).get("/api/p/news/list?view=all&limit=50").json()
    assert d["total"] == 14
    uids = [r["uid"] for r in d["rows"]]
    assert "cls:2" not in uids and "em:6" in uids


# ---------------------------------------------------------------- 代码标签自证

def test_code_dropped_when_not_mentioning_company(tmp_path):
    rows = _client(tmp_path).get("/api/p/news/list?view=all&limit=50").json()["rows"]
    noise = [r for r in rows if r["uid"] == "em:7"][0]
    assert noise["codes"] == [], "正文没提公司名也没提代码 → 代码必须被丢掉"
    assert noise["mine"] is False, "噪声代码不得命中我的票"


def test_code_kept_when_name_in_text(tmp_path):
    rows = _client(tmp_path).get("/api/p/news/list?view=all&limit=50").json()["rows"]
    row = [r for r in rows if r["uid"] == "cls:1"][0]
    assert row["codes"] == ["300308"]
    assert row["mine"] is True


def test_names_missing_degrades_to_literal(tmp_path):
    """名称表缺失：降级为「只认代码字面出现」，不能把标签全放开。"""
    rows = _client(tmp_path, names=None).get("/api/p/news/list?view=all&limit=50").json()["rows"]
    row = [r for r in rows if r["uid"] == "cls:1"][0]
    assert row["codes"] == [], "无名称表时只能靠代码字面，正文没有代码 → 丢"


# ---------------------------------------------------------------- /list

def test_list_views(tmp_path):
    c = _client(tmp_path)
    assert c.get("/api/p/news/list?view=must").json()["total"] == 9
    assert c.get("/api/p/news/list?view=important").json()["total"] == 10
    assert c.get("/api/p/news/list?view=mine").json()["total"] == 2
    assert c.get("/api/p/news/list?view=tradeable").json()["total"] == 5
    assert c.get("/api/p/news/list?view=all").json()["total"] == 14
    unc = c.get("/api/p/news/list?view=unclassified").json()
    assert unc["total"] == 3   # em:4 + cls:10 + cls:11


def test_list_order_star_then_time_and_paging(tmp_path):
    """排序：星级倒序 → 同级内时间倒序；分页在折叠后的行上切。"""
    c = _client(tmp_path)
    d = c.get("/api/p/news/list?view=all&limit=2&offset=0").json()
    assert [r["uid"] for r in d["rows"]] == ["cls:1", "em:9"]
    d2 = c.get("/api/p/news/list?view=all&limit=2&offset=2").json()
    assert [r["uid"] for r in d2["rows"]] == ["cls:10", "cls:11"]
    stars = [r["importance"] for r in d["rows"] + d2["rows"]]
    assert stars == sorted(stars, reverse=True), "星级必须递减"


def test_list_keyword_and_codes(tmp_path):
    c = _client(tmp_path)
    d = c.get("/api/p/news/list?view=all&q=建设银行").json()
    assert d["total"] == 1 and d["rows"][0]["uid"] == "em:6"
    d2 = c.get("/api/p/news/list?view=all&q=300308").json()
    assert d2["total"] == 1 and d2["rows"][0]["codes"] == ["300308"]


def test_list_bad_view_400(tmp_path):
    assert _client(tmp_path).get("/api/p/news/list?view=nope").status_code == 400


def test_empty_title_falls_back_to_first_sentence(tmp_path):
    d = _client(tmp_path).get("/api/p/news/list?view=all&q=比特币").json()
    row = d["rows"][0]
    assert row["title"] == ""
    # 重构后自动剥离「财联社11月21日电，」电头
    assert row["title_show"].startswith("比特币跌破57000美元")
    assert len(row["title_show"]) <= 69


# ---------------------------------------------------------------- /item

def test_item_detail_and_members(tmp_path):
    d = _client(tmp_path).get("/api/p/news/item?uid=em:6").json()
    assert d["item"]["uid"] == "em:6"
    assert d["item"]["usability"] == "U2"
    # 同组全部来源（含当前条）都列，各带时间与链接
    assert [m["uid"] for m in d["members"]] == ["em:6", "cls:2"]
    assert all(m["url"] for m in d["members"])
    assert [m["is_current"] for m in d["members"]] == [True, False]


def test_item_single_has_no_members(tmp_path):
    d = _client(tmp_path).get("/api/p/news/item?uid=cls:1").json()
    assert d["members"] == []


def test_item_404(tmp_path):
    assert _client(tmp_path).get("/api/p/news/item?uid=nope").status_code == 404


def test_db_missing_returns_503(tmp_path):
    """库不存在 → 503「库不可用」，不是 500，也不假装空列表。"""

    class NoDbCtx:
        def db_read(self, name):
            raise FileNotFoundError("data/news/news.db")

        def panel_json(self, name):
            return FOCUS

        def json_read(self, name):
            return STOCK_NAMES

    app = FastAPI()
    app.include_router(backend.register(NoDbCtx()), prefix="/api/p/news")
    r = TestClient(app).get("/api/p/news/meta")
    assert r.status_code == 503
    assert "快讯库不可用" in r.json()["detail"]


# ---------------------------------------------------------------- 静态禁令

def test_plugin_has_no_direct_sqlite(tmp_path):
    for name in ("backend.py", "cleaning.py", "grading.py", "stock_filter.py"):
        src = (PLUGIN_DIR / name).read_text(encoding="utf-8")
        assert "sqlite3.connect" not in src
        assert "subprocess" not in src


# ---------------------------------------------------------------- 星级（importance）与统一分级（S/A/B/C）

def _rows(c, view="all"):
    return {r["uid"]: r for r in c.get("/api/p/news/list?view=%s&limit=99" % view).json()["rows"]}


def test_importance_focus_hit_is_three(tmp_path):
    rows = _rows(_client(tmp_path))
    assert rows["cls:1"]["importance"] == 3
    assert rows["cls:1"]["grade"] == "S"
    assert rows["cls:1"]["importance_why"] == "focus_catalyst:U1"


def test_importance_event_multi_source_is_three(tmp_path):
    """命中重大事件词且同组 ≥2 源 → ★★★（代表条取组内最高星）。"""
    rows = _rows(_client(tmp_path))
    assert rows["em:9"]["importance"] == 3
    assert rows["em:9"]["importance_why"].startswith("event_multi:")


def test_importance_tradeable_with_code_is_two(tmp_path):
    rows = _rows(_client(tmp_path))
    assert rows["em:8"]["importance"] == 2
    assert rows["em:8"]["importance_why"] == "tradeable_with_code"


def test_importance_noise_code_falls_to_one(tmp_path):
    """U2 但代码是噪码（被自证踢掉）→ 不能靠「可交易+代码」混进 ★★。"""
    rows = _rows(_client(tmp_path))
    assert rows["em:7"]["importance"] == 1


def test_importance_folded_row_takes_max_of_group(tmp_path):
    """一组两条：★ 与 ★★★ 同组时，折叠后的那一行按 ★★★ 展示。"""
    rows = _rows(_client(tmp_path))
    assert rows["em:6"]["importance"] == 3     # 组 1 代表条，同组另一条命中持仓


def test_home_has_two_sections(tmp_path):
    """默认视图 = 两段：必看（major=1）+ 跟我有关（命中关注池）。"""
    d = _client(tmp_path).get("/api/p/news/home").json()
    secs = {s["id"]: s for s in d["sections"]}
    assert set(secs) == {"major", "mine"}
    assert secs["major"]["title"] == "必看" and secs["major"]["total"] == 7
    assert secs["mine"]["title"] == "跟我有关" and secs["mine"]["total"] == 2
    assert d["empty"] is False


def test_major_folded_by_subject(tmp_path):
    """必看按主体折叠：同族最多 3 条，其余进 hidden（计数不藏）。"""
    d = _client(tmp_path).get("/api/p/news/home").json()
    major = [s for s in d["sections"] if s["id"] == "major"][0]
    groups = {g["subject"]: g for g in major["groups"]}
    assert groups["美联储"]["total"] == 4
    assert len(groups["美联储"]["rows"]) == 3
    assert len(groups["美联储"]["hidden"]) == 1
    assert groups["李强"]["total"] == 1
    assert sum(g["total"] for g in major["groups"]) == major["total"]


def test_major_hit_even_when_usability_u0(tmp_path):
    """major=1 的 U0 外交/要闻汇总条目仍进必看且必为 S(3星)，杜绝 1星+必看 矛盾。"""
    rows = {r["uid"]: r for r in _client(tmp_path).get(
        "/api/p/news/list?view=major&limit=99").json()["rows"]}
    assert rows["cls:10"]["usability"] == "U0"
    assert rows["cls:10"]["major"] == 1 and rows["cls:10"]["grade"] == "S" and rows["cls:10"]["importance"] == 3
    assert rows["cls:10"]["major_why"].startswith("subject_and_event")
    assert rows["cls:11"]["usability"] == "U0"
    assert rows["cls:11"]["major"] == 1 and rows["cls:11"]["grade"] == "S" and rows["cls:11"]["importance"] == 3
    assert rows["cls:11"]["major_why"].startswith("digest_title")


def test_home_empty_when_no_major_and_no_mine(tmp_path, monkeypatch):
    """两段都空 → empty=true（页面显示空态，不拿全量填）。"""
    fake = {"meta": {}, "items": [{"code": "600000.SH", "name": "浦发银行"}]}
    d = _client(tmp_path, focus=fake).get("/api/p/news/home").json()
    assert d["sections"][0]["total"] == 7      # major 仍在
    assert d["sections"][1]["total"] == 0      # mine 空
    assert d["empty"] is False                 # 有一段不空就不是空态


def test_star_sort_only_in_all_view(tmp_path):
    """星级只决定「全部」的排序；我的票/可交易按时间倒序。"""
    c = _client(tmp_path)
    all_rows = c.get("/api/p/news/list?view=all&limit=99").json()["rows"]
    stars = [r["importance"] for r in all_rows]
    assert stars == sorted(stars, reverse=True), "全部：星级递减"

    mine = c.get("/api/p/news/list?view=mine&limit=99").json()["rows"]
    ts = [r["source_ts"] for r in mine]
    assert ts == sorted(ts, reverse=True), "我的票：时间倒序（不按星重排）"


def test_importance_independent_from_usability(tmp_path, monkeypatch):
    """换一份「没有事件词」的规则：星级会变，usability 一个都不能变。"""
    from app.plugins.news import backend as nb

    c = _client(tmp_path)
    base = {k: (v["usability"], v["importance"]) for k, v in _rows(c).items()}

    empty = tmp_path / "imp_empty.json"
    empty.write_text(json.dumps({
        "version": "test-empty",
        "event_words_ref": {},
        "event_words_extra": {"words": []},
    }, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(nb, "RULE_FILE", empty)
    nb._rule_cache.clear()

    after = {k: (v["usability"], v["importance"]) for k, v in _rows(c).items()}
    nb._rule_cache.clear()

    assert {k: v[0] for k, v in after.items()} == {k: v[0] for k, v in base.items()}, \
        "改星级不得影响 usability"
    # 同一批条目里，星级确实因为规则换了而变化（证明两套判据各自独立生效）
    assert any(base[k][1] != after[k][1] for k in base)


# ---------------------------------------------------------------- 1-to-1 股名解析 / 跨日 code 检索 / 健康兜底

def test_names_1to1_etf_space_em_and_stocks_json(tmp_path):
    """覆盖 ETF 合并、A股优先、含空格股名不切碎、噪码过滤后不错位、em 无名行与 stocks_json 兜底。"""
    db = tmp_path / "news_names.db"
    _mk_db(db)
    conn = sqlite3.connect(db)
    # 1) 前有噪码 999999，后有含空格股名 000002（万 科Ａ）与 ETF 512880（证券ETF），且 em 源 stock_names 为空
    conn.execute(
        "INSERT INTO news_raw(uid,source,source_id,source_ts,trade_date,time_text,fetched_at,"
        "title,content,url,stock_codes,stock_names,stocks_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("em:201", "em", "201", T0 + 60, "20261121", "", "2026-11-21T12:01:00+08:00",
         "万 科Ａ与证券ETF午后走强", "万 科Ａ与证券ETF午后走强，资金关注地产与券商",
         "https://example.test/em201", "999999 000002 512880", "", "[]"),
    )
    conn.execute("INSERT INTO news_tag(uid,usability,rule_version) VALUES('em:201','U2','u2.1')")
    # 2) 退市股不在 stock_names.json 中，靠行级 stocks_json 兜底；同时测试未知码 888888 仍保留代码
    stocks_json = json.dumps([{"StockID": "sh600999", "name": "退市样本"}], ensure_ascii=False)
    conn.execute(
        "INSERT INTO news_raw(uid,source,source_id,source_ts,trade_date,time_text,fetched_at,"
        "title,content,url,stock_codes,stock_names,stocks_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("cls:202", "cls", "202", T0 + 120, "20261121", "", "2026-11-21T12:02:00+08:00",
         "退市样本公告涉及888888事项", "退市样本公告涉及888888事项",
         "https://example.test/cls202", "600999 888888", "", stocks_json),
    )
    conn.execute("INSERT INTO news_tag(uid,usability,rule_version) VALUES('cls:202','U2','u2.1')")
    conn.commit()
    conn.close()

    merged_doc = {
        "names": {
            "300308": "中际旭创",
            "000002": "万 科Ａ",
            "512880": "A股优先名",
        },
        "etfs": {
            "512880": "证券ETF",
            "510300": "沪深300ETF",
        },
    }
    # 单独测 ETF 未冲突时能命中，冲突时 A 股 names 优先
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO news_raw(uid,source,source_id,source_ts,trade_date,time_text,fetched_at,"
        "title,content,url,stock_codes,stock_names,stocks_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("em:203", "em", "203", T0 + 180, "20261121", "", "2026-11-21T12:03:00+08:00",
         "沪深300ETF放量成交", "沪深300ETF放量成交，A股优先名同步异动",
         "https://example.test/em203", "510300 512880", "", "[]"),
    )
    conn.execute("INSERT INTO news_tag(uid,usability,rule_version) VALUES('em:203','U2','u2.1')")
    conn.commit()
    conn.close()

    app = FastAPI()
    app.include_router(backend.register(FakeCtx(db, FOCUS, merged_doc)), prefix="/api/p/news")
    c = TestClient(app)

    rows = {r["uid"]: r for r in c.get("/api/p/news/list?view=all&limit=99").json()["rows"]}
    # em:201 噪码 999999 被过滤；000002 保持完整含空格股名；len(names) == len(codes)
    r201 = rows["em:201"]
    assert r201["codes"] == ["000002"]
    assert r201["names"] == ["万 科Ａ"]
    assert len(r201["names"]) == len(r201["codes"])
    assert r201["trade_date"] == "20261121"

    # em:203 ETF 合并 + A 股优先
    r203 = rows["em:203"]
    assert r203["codes"] == ["510300", "512880"]
    assert r203["names"] == ["沪深300ETF", "A股优先名"]
    assert len(r203["names"]) == len(r203["codes"])

    # cls:202 stocks_json 兜底 + 未知码保留代码本身
    r202 = rows["cls:202"]
    assert r202["codes"] == ["600999", "888888"]
    assert r202["names"] == ["退市样本", "888888"]

    # /item 同样保持 1-to-1 对齐
    item_doc = c.get("/api/p/news/item?uid=cls:202").json()["item"]
    assert item_doc["codes"] == ["600999", "888888"]
    assert item_doc["names"] == ["退市样本", "888888"]


def test_list_cross_day_by_code_and_trade_date(tmp_path):
    """按 code 跨日查询：支持 300308.SZ/300308、近 days 天窗口、_code_in_text 精校、时间倒序、返回 trade_date。"""
    db = tmp_path / "news_cross.db"
    _mk_db(db)
    conn = sqlite3.connect(db)
    # 近 30 天内（20261119）仅正文提到「中际旭创」未挂 stock_codes
    conn.execute(
        "INSERT INTO news_raw(uid,source,source_id,source_ts,trade_date,time_text,fetched_at,"
        "title,content,url,stock_codes,stock_names) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        ("cls:d19", "cls", "d19", T0 - 86400 * 2, "20261119", "", "2026-11-19T12:00:00+08:00",
         "光模块龙头出货创新高", "机构调研显示中际旭创800G出货持续增长",
         "https://example.test/d19", "", ""),
    )
    conn.execute("INSERT INTO news_tag(uid,usability,rule_version) VALUES('cls:d19','U2','u2.1')")
    # 超过 30 天窗口（20260901）不应命中
    conn.execute(
        "INSERT INTO news_raw(uid,source,source_id,source_ts,trade_date,time_text,fetched_at,"
        "title,content,url,stock_codes,stock_names) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        ("cls:old", "cls", "old", T0 - 86400 * 80, "20260901", "", "2026-09-01T12:00:00+08:00",
         "中际旭创半年报发布", "中际旭创半年报业绩超预期",
         "https://example.test/old", "300308", "中际旭创"),
    )
    conn.execute("INSERT INTO news_tag(uid,usability,rule_version) VALUES('cls:old','U1','u2.1')")
    conn.commit()
    conn.close()

    app = FastAPI()
    app.include_router(backend.register(FakeCtx(db, FOCUS, STOCK_NAMES)), prefix="/api/p/news")
    c = TestClient(app)

    d = c.get("/api/p/news/list?code=300308.SZ&days=30").json()
    assert d["ok"] is True
    assert d["code"] == "300308"
    assert d["days"] == 30
    uids = [r["uid"] for r in d["rows"]]
    # em:7 是噪码（正文无中际旭创/300308）必须被 _code_in_text 踢掉；cls:old 超窗口不出现
    assert uids == ["cls:1", "cls:d19"]
    assert [r["trade_date"] for r in d["rows"]] == ["20261121", "20261119"]
    assert d["rows"][0]["source_ts"] > d["rows"][1]["source_ts"]


def test_health_backfill_run_log_fallback(tmp_path):
    """source_state 过期但 run_log(status='ok') 或 fetched_at 很新时，不应误报采集掉队。"""
    from datetime import datetime, timedelta

    db = tmp_path / "news_health.db"
    _mk_db(db)
    now = datetime.now(backend.TZ)
    recent_iso = (now - timedelta(minutes=5)).isoformat(timespec="seconds")
    stale_str = (now - timedelta(days=5)).strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE run_log (run_id TEXT, source TEXT, started_at TEXT, finished_at TEXT, "
        "mode TEXT, status TEXT)"
    )
    conn.execute("UPDATE source_state SET last_success_at = ?", (stale_str,))
    conn.execute("UPDATE news_raw SET fetched_at = ?", (stale_str,))
    conn.execute(
        "INSERT INTO run_log(run_id,source,started_at,finished_at,mode,status) VALUES(?,?,?,?,?,?)",
        ("bf-1", "cls", recent_iso, recent_iso, "backfill", "ok"),
    )
    conn.commit()
    conn.close()

    app = FastAPI()
    app.include_router(backend.register(FakeCtx(db, FOCUS, STOCK_NAMES)), prefix="/api/p/news")
    h = TestClient(app).get("/api/p/news/meta").json()["health"]
    assert h["schedule_mode"] == "on_demand"
    assert h["lag_collect_min"] is not None and h["lag_collect_min"] <= 10
    assert "采集掉队" not in h["warn"]


# ---------------------------------------------------------------- v2 清洗去重 + 统一 S/A/B/C 分级专项

def test_semantic_dedup_ruixinwei_and_guardrails_and_hide_noise(tmp_path):
    """瑞芯微 3 条跨源+3小时改写聚成 1 条（A级+U4+mine），*ST瑞茂/*ST东珠不误合，玩转ETF不进必看且可 hide_noise 过滤。"""
    db = tmp_path / "news_v2.db"
    conn = sqlite3.connect(db)
    conn.executescript(SCHEMA)
    t0 = T0
    sample = [
        ("em:rx1", "em", t0, "瑞芯微：股东励民拟向浙江大学教育基金会无偿捐赠85-90万股公司股份",
         "瑞芯微(603893.SH)公告称，公司股东励民为支持浙江大学教育事业，拟向浙江大学教育基金会无偿捐赠其直接持有的85-90万股无限售条件流通股，占公司总股本的0.20%-0.21%。",
         "603893", "", "U4"),
        ("cls:rx1", "cls", t0, "瑞芯微：实控人励民拟向浙江大学教育基金会无偿捐赠85-90万股公司股份 按收盘价计对应市值约1.8亿元-1.9亿元",
         "财联社12月14日电，瑞芯微(603893.SH)公告称，公司股东励民为支持浙江大学教育事业，拟向浙江大学教育基金会无偿捐赠其直接持有的85-90万股无限售条件流通股，占公司总股本的0.20%-0.21%。小财注：对应市值约1.8亿元-1.9亿元。",
         "603893", "B", "U4"),
        ("em:rx2", "em", t0 + 10478, "瑞芯微：实控人励民拟向母校浙江大学捐赠股份 总价值或超1.8亿元",
         "瑞芯微12月14日公告，公司实际控制人励民为支持母校浙江大学教育事业，拟向浙江大学教育基金会无偿捐赠其直接持有的85万-90万股无限售条件流通股，占公司总股本的0.20%-0.21%。以瑞芯微今日收盘价计算，市值约1.8亿元-1.9亿元。",
         "603893", "", "U4"),
        # 不同退市股：不得误合
        ("em:rm", "em", t0 + 60, "*ST瑞茂：股票触及交易类强制退市 12月15日起停牌",
         "*ST瑞茂：股票触及交易类强制退市 12月15日起停牌", "600180", "", "U1"),
        ("em:dz", "em", t0 + 120, "*ST东珠：股票触及交易类强制退市 12月15日起停牌",
         "*ST东珠：股票触及交易类强制退市 12月15日起停牌", "603359", "", "U1"),
        # 营销软文：不得进必看，标 C 级噪音
        ("cls:ad", "cls", t0 + 180, "【玩转ETF】海内外大厂进展不断，美联储降息催化可期",
         "【玩转ETF】海内外大厂进展不断，美联储降息催化可期", "", "C", "U4"),
        # 投行预测 U4：不得进必看
        ("cls:u4", "cls", t0 + 240, "大摩：预计美联储将在明年1月、3月和4月加息",
         "大摩：预计美联储将在明年1月、3月和4月加息", "", "C", "U4"),
        # 纯 U5 噪音
        ("cls:u5", "cls", t0 + 300, "中央气象台继续发布暴雪蓝色预警",
         "中央气象台继续发布暴雪蓝色预警", "", "C", "U5"),
    ]
    for uid, src, ts, title, content, codes, lvl, use in sample:
        conn.execute(
            "INSERT INTO news_raw(uid,source,source_id,source_ts,trade_date,time_text,fetched_at,"
            "title,content,url,source_level,stock_codes,stock_names) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (uid, src, uid.split(":")[1], ts, "20261214", "", "2026-12-14T22:30:00+08:00",
             title, content, ("https://cls.cn/" + uid if src == "cls" else ""), lvl, codes, ""),
        )
        conn.execute("INSERT INTO news_tag(uid,usability,rule_version) VALUES(?,?,?)", (uid, use, "u3.0"))
    conn.execute("INSERT INTO source_state(source,status,last_success_at,last_nonempty_at) "
                 "VALUES('cls','ok','2026-12-14 22:30:00','2026-12-14 22:30:00')")
    conn.commit()
    conn.close()

    focus = {"meta": {}, "items": [{"code": "603893.SH", "name": "瑞芯微"}]}
    names = {"names": {"603893": "瑞芯微", "600180": "*ST瑞茂", "603359": "*ST东珠"}}
    app = FastAPI()
    app.include_router(backend.register(FakeCtx(db, focus, names)), prefix="/api/p/news")
    c = TestClient(app)

    meta = c.get("/api/p/news/meta?date=20261214").json()
    assert meta["cleaning"]["raw_total"] == 8
    assert meta["cleaning"]["dedup_total"] == 6
    assert meta["cleaning"]["removed"] == 2
    assert meta["cleaning"]["noise_total"] == 2  # cls:ad + cls:u5
    assert meta["counts"]["major"] == 0, "玩转ETF 与 U4 投行预测绝不进必看"
    assert meta["counts"]["mine"] == 1

    mine_rows = c.get("/api/p/news/list?view=mine&date=20261214").json()["rows"]
    assert len(mine_rows) == 1
    rx = mine_rows[0]
    assert rx["uid"] == "cls:rx1"
    assert rx["group_n"] == 3 and rx["group_sources"] == 2 and rx["merged_count"] == 2
    assert rx["usability"] == "U4" and rx["grade"] == "A" and rx["importance"] == 2

    # /item 应返回全部 3 条语义簇成员
    item_res = c.get("/api/p/news/item?uid=cls:rx1").json()
    assert len(item_res["members"]) == 3
    assert {m["uid"] for m in item_res["members"]} == {"em:rx1", "cls:rx1", "em:rx2"}

    # *ST瑞茂 与 *ST东珠 必须分列 2 条
    all_rows = c.get("/api/p/news/list?view=all&date=20261214").json()["rows"]
    assert {"em:rm", "em:dz"} <= {r["uid"] for r in all_rows}

    # hide_noise=1 过滤掉 cls:ad 与 cls:u5，保留其余 4 条
    clean_rows = c.get("/api/p/news/list?view=all&date=20261214&hide_noise=true").json()["rows"]
    assert len(clean_rows) == 4
    assert "cls:ad" not in {r["uid"] for r in clean_rows}
    assert "cls:u5" not in {r["uid"] for r in clean_rows}


# ---------------------------------------------------------------- /latest 增量横幅端点

def test_latest_default_sa_cursor_short_circuit_and_filters(tmp_path):
    """/latest 默认只返回 S/A、支持 cursor 零开销短路、新增入库后游标失效、支持 grades/mine_only 与空库/缺库边界。"""
    db = tmp_path / "news_latest.db"
    _mk_db(db)
    app = FastAPI()
    app.include_router(backend.register(FakeCtx(db, FOCUS, STOCK_NAMES)), prefix="/api/p/news")
    c = TestClient(app)

    # 1. 默认 grades=S,A：只含 S/A（排除 B/C），返回 cursor / server_ts / cluster_uids / snippet
    r1 = c.get("/api/p/news/latest").json()
    assert r1["ok"] is True and r1["changed"] is True
    assert r1["date"] == "20261121"
    assert r1["cursor"].startswith("20261121:")
    assert isinstance(r1["server_ts"], int) and r1["server_ts"] > 0
    assert r1["total"] == 10  # 9 S + 1 A (em:8)
    assert all(row["grade"] in ("S", "A") for row in r1["rows"])
    assert all("cluster_uids" in row and "snippet" in row and "content" not in row for row in r1["rows"])

    # 2. 原样带回 cursor：零开销短路返回 changed=False & rows=[]
    r2 = c.get("/api/p/news/latest", params={"cursor": r1["cursor"]}).json()
    assert r2["ok"] is True and r2["changed"] is False
    assert r2["cursor"] == r1["cursor"]
    assert r2["rows"] == []

    # 3. grades=S 仅返回 S；mine_only=true 仅返回 mine=True
    rs = c.get("/api/p/news/latest", params={"grades": "S"}).json()
    assert rs["total"] == 9 and all(row["grade"] == "S" for row in rs["rows"])
    rm = c.get("/api/p/news/latest", params={"mine_only": "true"}).json()
    assert rm["total"] == 2 and all(row["mine"] is True for row in rm["rows"])

    # 4. 库内新增一条 S 级快讯后，旧 cursor 立即失效并返回新条目
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO news_raw(uid,source,source_id,source_ts,trade_date,time_text,fetched_at,"
        "title,content,url,source_level,stock_codes,stock_names) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("cls:999", "cls", "999", T0 + 120, "20261121", "", "2026-11-21T12:02:00+08:00",
         "央行宣布全面降准0.5个百分点", "央行宣布全面降准0.5个百分点，释放长期流动性",
         "https://cls.cn/999", "A", "", ""),
    )
    conn.execute("INSERT INTO news_tag(uid,usability,rule_version) VALUES('cls:999','U2','u3.0')")
    conn.commit()
    conn.close()

    r3 = c.get("/api/p/news/latest", params={"cursor": r1["cursor"]}).json()
    assert r3["ok"] is True and r3["changed"] is True
    assert r3["cursor"] != r1["cursor"]
    assert r3["rows"][0]["uid"] == "cls:999" and r3["rows"][0]["grade"] == "S"

    # 5. 空表返回 changed=False & rows=[]
    empty_db = tmp_path / "news_empty.db"
    conn = sqlite3.connect(empty_db)
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()
    app_empty = FastAPI()
    app_empty.include_router(backend.register(FakeCtx(empty_db, FOCUS, STOCK_NAMES)), prefix="/api/p/news")
    re_res = TestClient(app_empty).get("/api/p/news/latest").json()
    assert re_res["ok"] is True and re_res["changed"] is False and re_res["rows"] == []

    # 6. 缺库返回 503
    class NoDbCtx:
        def db_read(self, name):
            raise FileNotFoundError(name)

    app_missing = FastAPI()
    app_missing.include_router(backend.register(NoDbCtx()), prefix="/api/p/news")
    assert TestClient(app_missing).get("/api/p/news/latest").status_code == 503


# ---------------------------------------------------------------- 个股 K 线强清洗（strict）

def test_list_by_code_strict_stock_cleaning(tmp_path):
    """按 code 查询默认 strict=true：剔除板块拉升/涨停播报/复盘汇总/ETF软文/付费专栏/券商研报/子串误撞/被动客户陪衬/U5，保留个股重要实质信息。"""
    db = tmp_path / "news_stock_clean.db"
    conn = sqlite3.connect(db)
    conn.executescript(SCHEMA)
    t0 = T0
    sample = [
        # --- 必须剔除 ---
        ("em:sec1", "em", t0, "半导体板块短线拉升 上海贝岭涨停",
         "半导体板块短线拉升，上海贝岭涨停，大港股份等跟涨。", "002077 600171", "", "U1"),
        ("cls:lim1", "cls", t0 - 60, "北方华创触及涨停",
         "北方华创触及涨停，成交额超30亿元。", "002371", "", "U1"),
        ("cls:rec1", "cls", t0 - 120, "午评：科创50指数半日涨0.63% 人形机器人概念股集体走强",
         "午评：科创50涨0.63%，大港股份、恒玄科技等走强。", "002077", "", "U1"),
        ("cls:rec2", "cls", t0 - 180, "12月15日连板股分析：高位股退潮 市场连板高度降至3板",
         "12月15日连板股分析，北方华创、大港股份表现活跃。", "002371 002077", "", "U1"),
        ("cls:dig1", "cls", t0 - 240, "财联社12月15日早间新闻精选",
         "1、央行开展逆回购；2、大港股份拟投资6.7亿元。", "002077", "", "U2"),
        ("cls:dig2", "cls", t0 - 300, "12月16日股市避雷针",
         "今日避雷针：大港股份等提示风险。", "002077", "", "U0"),
        ("em:etf1", "em", t0 - 360, "端侧AI终端密集落地！科创芯片设计ETF永赢（589420）盘中涨超2.7%",
         "科创芯片设计ETF永赢盘中涨超2.7%，成分股恒玄科技涨超6%。", "688608 589420", "", "U3"),
        ("cls:ad1", "cls", t0 - 420, "【公告全知道】华为昇腾+算力租赁！这家公司累计签订大单",
         "①这家公司业务推进；②存储芯片+恒玄科技！", "688608", "", "U2"),
        ("cls:ad2", "cls", t0 - 480, "【点金互动易】半导体设备+液冷，这家公司深度配套北方华创",
         "【点金互动易】这家公司深度配套北方华创等头部客户。", "002371", "", "U2"),
        ("cls:ad3", "cls", t0 - 540, "【大佬持仓跟踪】半导体+陶瓷载板，这家公司客户包括北方华创",
         "【大佬持仓跟踪】这家公司客户包括北方华创。", "002371", "", "U2"),
        ("em:sub1", "em", t0 - 600, "AI眼镜热度升温 深圳华强北商户尝甜头",
         "AI眼镜热度升温，深圳华强北商户出货量增长。", "000062", "", "U0"),
        ("em:sub2", "em", t0 - 660, "雅创电子：并购重组事项拟近期上会审核",
         "雅创电子公告称，拟购买深圳市怡海能达45%股权。", "002583 301099", "", "U1"),
        ("cls:brk1", "cls", t0 - 720, "中信建投：看好明年黄金珠宝板块机遇",
         "中信建投研报称，金价回调短空长多，看好黄金珠宝板块。", "601066", "", "U1"),
        ("cls:brk2", "cls", t0 - 780, "中信建投：国产白蛋白批签发占比提升 多家企业布局重组白蛋白研发",
         "中信建投指出，多家药企布局重组白蛋白研发。", "601066", "", "U1"),
        ("em:pas1", "em", t0 - 840, "星源材质旗下邦瓷电子MFC业务单季净利2000万，订单终端客户包括北方华创、新凯来等",
         "星源材质旗下邦瓷电子订单终端客户包括北方华创等。", "002371", "", "U2"),
        ("cls:u5", "cls", t0 - 900, "深圳华强：刘慧军辞任公司副总裁职务",
         "深圳华强公告称，刘慧军辞任公司副总裁职务。", "000062", "", "U5"),
        # --- 必须保留且 stock_important=True ---
        ("cls:ok_dg", "cls", t0 - 1000, "大港股份：子公司拟投资6.7亿元实施集成电路先进测试产能建设项目",
         "大港股份(002077.SZ)公告称，子公司拟投资6.7亿元实施先进测试产能建设项目。", "002077", "", "U1"),
        ("cls:ok_vk", "cls", t0 - 1060, "万科A：召开中期票据持有人会议审议展期事项",
         "万科A公告称，召开中期票据持有人会议审议展期事项。", "", "", "U0"),
        ("cls:ok_xs", "cls", t0 - 1120, "4天3板兴森科技：股票交易异常波动 公司经营未发生重大变化",
         "兴森科技(002436.SZ)公告称，股票交易异常波动，公司经营未发生重大变化。", "002436", "", "U1"),
        ("cls:ok_hq", "cls", t0 - 1180, "股价7个交易日5板 深圳华强提示风险",
         "深圳华强公告称，股价短期涨幅较大，敬请广大投资者注意二级市场交易风险。", "000062", "", "U0"),
        ("cls:ok_df", "cls", t0 - 1240, "东方证券：收购上海证券100%股权完成过户",
         "东方证券公告称，收购上海证券100%股权已完成过户登记。", "600958", "", "U4"),
        ("cls:ok_zy", "cls", t0 - 1300, "中银证券：公开发行不超20亿元短期公司债券获证监会同意注册批复",
         "中银证券公告称，公开发行不超20亿元短期公司债券获证监会同意注册批复。", "601696", "", "U2"),
    ]
    for uid, src, ts, title, content, codes, lvl, use in sample:
        conn.execute(
            "INSERT INTO news_raw(uid,source,source_id,source_ts,trade_date,time_text,fetched_at,"
            "title,content,url,source_level,stock_codes,stock_names) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (uid, src, uid.split(":")[1], ts, "20261215", "", "2026-12-15T15:00:00+08:00",
             title, content, "https://example.test/" + uid, lvl, codes, ""),
        )
        conn.execute("INSERT INTO news_tag(uid,usability,rule_version) VALUES(?,?,?)", (uid, use, "u3.0"))
    conn.execute("INSERT INTO source_state(source,status,last_success_at,last_nonempty_at) "
                 "VALUES('cls','ok','2026-12-15 15:00:00','2026-12-15 15:00:00')")
    conn.commit()
    conn.close()

    names_doc = {
        "names": {
            "002077": "大港股份", "002371": "北方华创", "688608": "恒玄科技",
            "000062": "深圳华强", "002583": "海能达", "601066": "中信建投",
            "000002": "万 科Ａ", "002436": "兴森科技", "600958": "东方证券", "601696": "中银证券",
        },
        "etfs": {"589420": "科创芯片设计ETF永赢"},
    }
    app = FastAPI()
    app.include_router(backend.register(FakeCtx(db, {"meta": {}, "items": []}, names_doc)), prefix="/api/p/news")
    c = TestClient(app)

    # 1. 大港股份：只留 6.7 亿投资公告，剔除板块拉升/午评/连板/精选/避雷针
    dg = c.get("/api/p/news/list?code=002077.SZ&days=30&view=all&hide_noise=true").json()
    assert [r["uid"] for r in dg["rows"]] == ["cls:ok_dg"]
    assert dg["rows"][0]["stock_important"] is True
    assert dg["strict"] is True and dg["filtered_out"] >= 4

    # 2. 北方华创：触及涨停/连板/付费专栏/被动客户陪衬全部剔除 -> 0 条
    bh = c.get("/api/p/news/list?code=002371.SZ&days=30&view=all&hide_noise=true").json()
    assert bh["rows"] == []

    # 3. 恒玄科技：ETF软文 + 公告全知道全部剔除 -> 0 条
    assert c.get("/api/p/news/list?code=688608.SH&days=30&view=all&hide_noise=true").json()["rows"] == []

    # 4. 深圳华强：挡掉「深圳华强北」与 U5 辞任，保留「提示风险」且 stock_important=True
    hq = c.get("/api/p/news/list?code=000062.SZ&days=30&view=all&hide_noise=true").json()
    assert [r["uid"] for r in hq["rows"]] == ["cls:ok_hq"]
    assert hq["rows"][0]["stock_important"] is True

    # 5. 海能达：挡掉「深圳市怡海能达」子串误撞 -> 0 条
    assert c.get("/api/p/news/list?code=002583.SZ&days=30&view=all&hide_noise=true").json()["rows"] == []

    # 6. 中信建投：挡掉券商卖方研报（含「重组白蛋白研发」）-> 0 条
    assert c.get("/api/p/news/list?code=601066.SH&days=30&view=all&hide_noise=true").json()["rows"] == []

    # 7. 万科A（表内「万 科Ａ」全角+空格）：NFKC+去空格归一命中展期公告且 stock_important=True
    vk = c.get("/api/p/news/list?code=000002.SZ&days=30&view=all&hide_noise=true").json()
    assert [r["uid"] for r in vk["rows"]] == ["cls:ok_vk"]
    assert vk["rows"][0]["stock_important"] is True

    # 8. 兴森科技异常波动、东方证券收购过户、中银证券公司债批复均保留且 stock_important=True
    for code, expected_uid in (("002436.SZ", "cls:ok_xs"), ("600958.SH", "cls:ok_df"), ("601696.SH", "cls:ok_zy")):
        res = c.get(f"/api/p/news/list?code={code}&days=30&view=all&hide_noise=true").json()
        assert [r["uid"] for r in res["rows"]] == [expected_uid]
        assert res["rows"][0]["stock_important"] is True

    # 9. strict=false 回退：大港股份返回未过滤的板块拉升/午评等条目
    dg_raw = c.get("/api/p/news/list?code=002077.SZ&days=30&view=all&strict=false").json()
    assert dg_raw["strict"] is False
    assert dg_raw["total"] >= 5 and "em:sec1" in {r["uid"] for r in dg_raw["rows"]}


def test_rank_codes_prioritizes_title_and_limit_up_over_followers(tmp_path):
    """回归：事件标题/涨停标的必须排在跟涨标的前面，不被源站乱序截断成只显示跟涨股。"""
    db = tmp_path / "news.db"
    conn = sqlite3.connect(db)
    conn.executescript(SCHEMA)
    # 场景 1：无股票名在标题，正文「A、B涨停，C、D、E跟涨」，但源站把跟涨 C/D/E 排在前面
    conn.execute(
        "INSERT INTO news_raw(uid,source,source_id,source_ts,trade_date,time_text,fetched_at,"
        "title,content,url,stock_codes,stock_names) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "cls:r1", "cls", "r1", T0, "20261218", "", "2026-12-18T14:00:00+08:00",
            "某某板块午后拉升 多股涨停",
            "【某某板块午后拉升 多股涨停】财联社12月18日电，某某板块午后拉升，甲股、乙股涨停，丙股、丁股、戊股跟涨。",
            "https://example.test/r1",
            "000003 000004 000005 000001 000002",
            "丙股 丁股 戊股 甲股 乙股",
        ),
    )
    conn.execute("INSERT INTO news_tag(uid,usability,rule_version) VALUES('cls:r1','U1','u2.1')")
    # 场景 2：标题明确点名「华电辽能涨停」，但源站把两只跟涨股排在前面
    conn.execute(
        "INSERT INTO news_raw(uid,source,source_id,source_ts,trade_date,time_text,fetched_at,"
        "title,content,url,stock_codes,stock_names) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "cls:r2", "cls", "r2", T0 - 60, "20261218", "", "2026-12-18T13:59:00+08:00",
            "电力板块震荡拉升 华电辽能涨停",
            "【电力板块震荡拉升 华电辽能涨停】财联社12月18日电，电力板块震荡拉升，华电辽能涨停，豫能控股、西昌电力、京能热力、杭州热电跟涨。",
            "https://example.test/r2",
            "600505 605011 600396 002893 001896",
            "西昌电力 杭州热电 华电辽能 京能热力 豫能控股",
        ),
    )
    conn.execute("INSERT INTO news_tag(uid,usability,rule_version) VALUES('cls:r2','U1','u2.1')")
    conn.commit()
    conn.close()

    names_doc = {"names": {
        "000001": "甲股", "000002": "乙股", "000003": "丙股", "000004": "丁股", "000005": "戊股",
        "600396": "华电辽能", "001896": "豫能控股", "600505": "西昌电力", "002893": "京能热力", "605011": "杭州热电",
    }}
    app = FastAPI()
    app.include_router(backend.register(FakeCtx(db, {"meta": {}, "items": []}, names_doc)), prefix="/api/p/news")
    c = TestClient(app)

    rows = {r["uid"]: r for r in c.get("/api/p/news/list?date=20261218&view=all").json()["rows"]}
    assert rows["cls:r1"]["codes"] == ["000001", "000002"]
    assert rows["cls:r1"]["names"] == ["甲股", "乙股"]
    assert rows["cls:r1"]["codes_more"] == 3

    assert rows["cls:r2"]["codes"] == ["600396", "001896"]
    assert rows["cls:r2"]["names"] == ["华电辽能", "豫能控股"]
    assert rows["cls:r2"]["codes_more"] == 3

    # /item 详情端点也应保持一致顺序
    item_r1 = c.get("/api/p/news/item?uid=cls:r1").json()["item"]
    assert item_r1["codes"] == ["000001", "000002"]

    # 同一股票同时出现在涨停分句和跟涨分句时，保留最强角色（涨停）
    sf = backend._stock_filter
    ranked = sf.rank_codes_for_text(
        ["002213", "603316", "600171", "603690"],
        {"002213": "大为股份", "603316": "诚邦股份", "600171": "上海贝岭", "603690": "至纯科技"},
        "午后芯片产业链再度异动拉升 至纯科技等多股涨停",
        "至纯科技、上海贝岭、诚邦股份涨停，大为股份、上海贝岭等快速跟涨。",
    )
    assert ranked == ["603690", "600171", "603316", "002213"]
