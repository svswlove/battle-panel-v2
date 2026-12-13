# -*- coding: utf-8 -*-
"""review 插件 HTTP 契约测试（4.5 建，4.8 补纸面 paper=1 真实断言）。

覆盖（对齐任务书 docs/task_review_md_4_5.md §3）：

1. `test_manifest_root_mount_readonly`：`backend.mount == "root"`、`data.text == ["daily_review"]`、
   `data.write` 为空、`daily_review` 确实登记在 `paths.READABLE_TEXT_DIR`；
2. `test_routes_only_get_review_md`：路由表只有 `/review.md` 且只有 GET、无 `/api` 前缀
   （core 负责拼）；
3. `test_review_md_real`：真实 `/api/review.md` → 200，键集合与旧端**逐字一致**，
   `html` 非空、`title` 非空、`charts` 双 null、`degraded=False`；第二次 → `cache="hit"`；
4. `test_review_md_date_404`：`?date=1900-01-01` → 404（精确日不回溯）；
5. `test_review_md_paper_real`：`?paper=1` → **200**（纸面完整管线，任务书 4.8），
   键集 = v6 十键 ∪ {paper, masthead, css, footer}，css 非空、paper=true、theme="paper"；
6. `test_review_md_empty_dir_404`：白名单指到空 tmp 目录 → 404（不编造内容）；
7. `test_render_review_inline_svg_and_strip_script`：`render.render_review` 把 MD 里的
   `charts/x.svg` 内联成 `<div class="rv-chart"><svg…>`，并剥掉 `<script>`；
8. `test_no_forbidden_imports`：review 插件源码 AST 级 import 扫描（禁 sqlite3 / common /
   core / xtquant / eltdx）；9. `test_backend_source_has_no_write_code`：backend/render/source/paper
   四份源码**无写盘动作**（`md2html.py` 是逐字冻结副本，CLI `main()` 才写文件，单独说明）。
10. 纸面单测（任务书 4.8）：CSS 作用域化六件套 + 垫片 + 前排/退潮合并表 + 纸面管线
   （`paper.py`），口径照搬旧端 `engine/tests/test_paper_sector_merge.py` 与
   `test_review_api.py` 的 PaperScopeCssTest。

> 真实数据断言只读 `夏天-activity/每日复盘/`（生产只读，不写）；临时用例全部落 `tmp_path`。
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import paths as core_paths  # noqa: E402
from app.core.contract import (  # noqa: E402
    find_forbidden_db_usage,
    find_forbidden_quote_usage,
    load_manifest,
)
from app.core.main import app  # noqa: E402
from app.plugins.review import backend  # noqa: E402
from app.plugins.review import paper as review_paper  # noqa: E402
from app.plugins.review import render as review_render  # noqa: E402
from app.plugins.review import source as review_source  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]
BACKEND_PY = PLUGIN_DIR / "backend.py"
RENDER_PY = PLUGIN_DIR / "render.py"
SOURCE_PY = PLUGIN_DIR / "source.py"
PAPER_PY = PLUGIN_DIR / "paper.py"
REVIEW_SIX_PY = PLUGIN_DIR / "review_six.py"
REVIEW_LEDGER_PY = PLUGIN_DIR / "review_ledger.py"

# 旧端 `api_review_md` 返回键（docs/misc_samples/keys_expected.json 的 /api/review.md）
EXPECTED_KEYS = {"date", "file", "title", "html", "mtime_ns", "charts",
                 "degraded", "error", "cache", "theme"}
# 纸面分支（paper=1）= 上面 10 键 ∪ 这 4 键（旧端 server.py:1898 口径）
EXPECTED_PAPER_KEYS = EXPECTED_KEYS | {"paper", "masthead", "css", "footer"}

# report.css 唯一源（与旧端同一份文件；不复制进插件）
REPORT_CSS = Path.home() / ".hanako" / "skills" / "report-builder" / "report.css"


@pytest.fixture(autouse=True)
def _reset_review_caches():
    """每个用例前后清缓存：扫描 TTL / LRU / 纸面 CSS 派生都是模块级状态，别互相污染。"""
    review_source.reset_caches()
    review_paper.reset_css_cache()
    yield
    review_source.reset_caches()
    review_paper.reset_css_cache()


# ---------------------------------------------------------------- 1. manifest


def test_manifest_root_mount_readonly() -> None:
    manifest = load_manifest(PLUGIN_DIR)
    assert manifest.id == "review"
    assert manifest.backend.mount == "root"
    assert manifest.backend.entry == "register"
    assert manifest.data_write == ()                     # 全只读，一条写都没有
    assert manifest.text_read == ("daily_review",)       # 只读文本目录声明
    assert manifest.data_read == ("track_pool.db",)      # 只读情绪库走 ctx.db_read
    assert manifest.quotes_read is True                  # 指数日线走 ctx.quotes
    for name in manifest.text_read:
        assert name in core_paths.READABLE_TEXT_DIR, name


def test_daily_review_dir_registered() -> None:
    """4.5 白名单登记：`daily_review` → 夏天-activity/每日复盘（路径推导自 WS，不写死盘符）。"""
    d = core_paths.text_dir("daily_review")
    assert d is not None
    assert d == core_paths.WS / "夏天-activity" / "每日复盘"


# ---------------------------------------------------------------- 2. 路由


class _FakeCtx:
    """只实现本插件用到的 ctx 面（text_dir）；目录可直接指定。"""

    id = "review"

    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)

    def text_dir(self, name: str) -> Path:
        if name != "daily_review":
            raise PermissionError("未声明 %s" % name)
        return self.directory


def test_routes_only_get_review_md(tmp_path: Path) -> None:
    router = backend.register(_FakeCtx(tmp_path))
    paths_ = [r.path for r in router.routes]
    assert set(paths_) == {"/review.md", "/review_six.json", "/review_ledger.json"}
    assert all(not p.startswith("/api") for p in paths_), "前缀由 core 拼（mount=root → /api）"
    for route in router.routes:
        assert getattr(route, "methods", set()) <= {"GET", "HEAD"}, "本插件只读"


# ---------------------------------------------------------------- 3~6. 真实端点


def test_review_md_real() -> None:
    """真实复盘 MD → 200，键集合与旧端逐字一致，html 非空。"""
    client = TestClient(app)
    res = client.get("/api/review.md")
    assert res.status_code == 200, res.text
    body: Dict[str, Any] = res.json()
    assert set(body) == EXPECTED_KEYS
    assert body["date"] and len(body["date"]) == 10          # YYYY-MM-DD
    assert body["file"] == "日复盘 %s.md" % body["date"]
    assert body["title"]
    assert isinstance(body["html"], str) and body["html"].strip()
    assert body["mtime_ns"] > 0
    assert body["charts"] == {"swimlane": None, "track": None}   # v6 默认不出图
    assert body["degraded"] is False and body["error"] is None
    assert body["theme"] == ""
    assert body["cache"] in ("hit", "miss")
    # 第二次同一指纹 → 命中缓存（前端 60s 轮询稳态零渲染）
    again = client.get("/api/review.md").json()
    assert again["cache"] == "hit"
    assert again["html"] == body["html"]


def test_review_md_theme_echo_and_cache_split() -> None:
    """`?theme=` 只回显 + 参与缓存键（不改变 v6 正文，charts 仍双 null）。"""
    client = TestClient(app)
    base = client.get("/api/review.md")
    if base.status_code != 200:
        pytest.skip("本机没有可用复盘 MD")
    themed = client.get("/api/review.md", params={"theme": "nightsail"})
    assert themed.status_code == 200
    body = themed.json()
    assert body["theme"] == "nightsail"
    assert body["charts"] == {"swimlane": None, "track": None}
    assert set(body) == EXPECTED_KEYS


def test_review_md_date_404() -> None:
    res = TestClient(app).get("/api/review.md", params={"date": "1900-01-01"})
    assert res.status_code == 404
    assert "复盘 MD 缺失" in res.json()["detail"]


def test_review_md_paper_real() -> None:
    """`paper=1` → 200 真实纸面载荷（任务书 4.8：纸面完整管线已迁移）。

    键集 = v6 十键 ∪ {paper, masthead, css, footer}（共 14 键）；`css` 非空（report.css
    作用域派生成功才算真成功），`paper=true`、`theme="paper"`、charts 双 null。
    """
    if not REPORT_CSS.exists():
        pytest.skip("report.css 唯一源不可用（%s）" % REPORT_CSS)
    client = TestClient(app)
    res = client.get("/api/review.md", params={"paper": 1})
    assert res.status_code == 200, res.text
    body: Dict[str, Any] = res.json()
    assert set(body) == EXPECTED_PAPER_KEYS
    assert body["paper"] is True
    assert body["theme"] == "paper"                    # 与 v6 主题维度隔离
    assert body["date"] and len(body["date"]) == 10
    assert body["file"] == "日复盘 %s.md" % body["date"]
    assert body["title"]
    assert isinstance(body["html"], str) and body["html"].strip()
    assert isinstance(body["masthead"], str) and "masthead" in body["masthead"]
    assert isinstance(body["footer"], str) and "colophon" in body["footer"]
    assert isinstance(body["css"], str) and body["css"].strip()
    assert "#panel-review .rv-paper" in body["css"]     # 作用域派生生效
    assert body["charts"] == {"swimlane": None, "track": None}
    assert body["degraded"] is False and body["error"] is None
    assert body["cache"] in ("hit", "miss")
    # 第二次同一指纹 → 命中缓存（paper 维度独立，不与 v6 抢条目）
    again = client.get("/api/review.md", params={"paper": 1}).json()
    assert again["cache"] == "hit"
    assert again["css"] == body["css"] and again["html"] == body["html"]


def _patch_paper_renderer(monkeypatch, fn) -> None:
    """把纸面渲染回调替换掉，打在**所有已加载的 paper 模块副本**上。

    为什么要遍历 sys.modules：core 用 spec_from_file_location 加载 backend，
    走不到包导入时会用 `_panel_v2_review_paper` 这类按路径加载的名字再加载一份 paper，
    两份模块对象的 `render_paper` 是各自独立的属性，只打一份可能不生效。
    """
    targets = {id(review_paper): review_paper}
    for name, mod in list(sys.modules.items()):
        if mod is None or not (name.endswith("_paper") or name.endswith(".paper")):
            continue
        if getattr(mod, "render_paper", None) is not None:
            targets[id(mod)] = mod
    for mod in targets.values():
        monkeypatch.setattr(mod, "render_paper", fn)


def test_review_md_paper_missing_css_is_failure(monkeypatch) -> None:
    """防御层（旧端 server.py:1907-1912）：渲染器返回缺 css 的「静默伪成功」→ 按失败处理（502）。"""
    def _fake(pick):
        return {"date": pick.date, "file": "f.md", "title": "t", "html": "<p>x</p>",
                "masthead": "<header></header>", "mtime_ns": pick.mtime_ns,
                "charts": {"swimlane": None, "track": None}}   # 无 css / 无 paper

    _patch_paper_renderer(monkeypatch, _fake)
    review_source.reset_caches()
    res = TestClient(app).get("/api/review.md", params={"paper": 1})
    assert res.status_code == 502
    assert "css" in res.json()["detail"]


def test_review_md_paper_render_error_not_500(monkeypatch) -> None:
    """纸面渲染抛错 → 走同一 degraded 机制：无历史成功内容 → 502（不裸 500、不 404）。"""
    def _boom(pick):
        raise RuntimeError("paper boom")

    _patch_paper_renderer(monkeypatch, _boom)
    review_source.reset_caches()
    res = TestClient(app).get("/api/review.md", params={"paper": 1})
    assert res.status_code == 502
    assert "paper boom" in res.json()["detail"]


def test_build_review_md_paper_from_tmp_md(tmp_path: Path) -> None:
    """插件级直调：tmp 目录的一份 MD 走纸面管线 → 14 键、masthead/css/html 非空。"""
    if not REPORT_CSS.exists():
        pytest.skip("report.css 唯一源不可用")
    md = ("# 日复盘 2026-10-23（周五 · 测试）\n\n> 数据时点：收盘\n\n"
          "## 一、板块\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
    (tmp_path / "日复盘 2026-10-23.md").write_text(md, encoding="utf-8")
    body = backend.build_review_md_paper(_FakeCtx(tmp_path), None)
    assert set(body) == EXPECTED_PAPER_KEYS
    assert body["date"] == "2026-10-23"
    assert body["paper"] is True and body["theme"] == "paper"
    assert body["degraded"] is False
    assert "mh-band" in body["masthead"]          # 报头速览带
    assert "table-wrapper" in body["html"]        # 完整管线（表格包 wrapper）
    assert "colophon" in body["footer"]
    assert "#panel-review .rv-paper" in body["css"]


def test_build_review_md_paper_date_404() -> None:
    """纸面分支同样：指定日期不存在 → 404（精确日不回溯）。"""
    res = TestClient(app).get("/api/review.md", params={"paper": 1, "date": "1900-01-01"})
    assert res.status_code == 404
    assert "复盘 MD 缺失" in res.json()["detail"]


def test_review_md_empty_dir_404(tmp_path: Path, monkeypatch) -> None:
    """白名单指到空目录 → 404（不是空 html，也不编造复盘）。"""
    empty = tmp_path / "daily_review_empty"
    empty.mkdir()
    monkeypatch.setitem(core_paths.READABLE_TEXT_DIR, "daily_review", empty)
    review_source.reset_caches()
    res = TestClient(app).get("/api/review.md")
    assert res.status_code == 404


def test_build_review_md_from_tmp_md(tmp_path: Path) -> None:
    """插件级直调（不走 HTTP 白名单）：tmp 目录里的一份 MD 能正常渲染，图表双 null。"""
    md = "# 日复盘 2026-10-23（周五 · 测试）\n\n正文 **加粗**。\n"
    (tmp_path / "日复盘 2026-10-23.md").write_text(md, encoding="utf-8")
    body = backend.build_review_md(_FakeCtx(tmp_path), None, None)
    assert set(body) == EXPECTED_KEYS
    assert body["date"] == "2026-10-23"
    assert body["file"] == "日复盘 2026-10-23.md"
    assert "日复盘 2026-10-23" in body["title"]
    assert "<strong>加粗</strong>" in body["html"]
    assert body["charts"] == {"swimlane": None, "track": None}
    assert body["degraded"] is False and body["error"] is None


# ---------------------------------------------------------------- 7. 渲染细节


def test_render_review_inline_svg_and_strip_script(tmp_path: Path) -> None:
    """`_inline_svg` 复刻旧端：`charts/*.svg` 内联成 `<div class="rv-chart"><svg>`；
    `<script>` 一律剥除；读不到的图**原样保留**（不编造）。"""
    charts = tmp_path / "charts"
    charts.mkdir()
    (charts / "swimlane.svg").write_text(
        '<svg width="10" height="10"><rect width="10" height="10" fill="#FFFFFF"/>'
        '<circle r="1"/></svg>', encoding="utf-8")
    md = (
        "# 日复盘 2026-10-23（周五）\n\n"
        "![泳道图](charts/swimlane.svg)\n\n"
        "![缺失图](charts/nope.svg)\n\n"
        "<script>alert(1)</script>\n"
    )
    p = tmp_path / "日复盘 2026-10-23.md"
    p.write_text(md, encoding="utf-8")

    pick = review_source.ReviewPick(path=str(p), date="2026-10-23",
                                    mtime_ns=p.stat().st_mtime_ns,
                                    size=p.stat().st_size)
    out = review_render.render_review(pick)

    assert out["date"] == "2026-10-23" and out["file"] == p.name
    assert out["charts"] == {"swimlane": None, "track": None}
    assert out["mtime_ns"] == pick.mtime_ns
    html = out["html"]
    assert '<div class="rv-chart"><svg' in html            # 内联成功
    assert 'fill="transparent"' in html                    # 白底 rect → 透明（深色主题可读）
    assert 'src="charts/nope.svg"' in html                 # 读不到的图原样保留，不编造
    assert "<script" not in html and "alert(1)" not in html


def test_render_review_raises_on_missing_file(tmp_path: Path) -> None:
    """MD 读不到 → RuntimeError（由 render_cached 捕获降级，不穿透成 500 之外的异常）。"""
    pick = review_source.ReviewPick(path=str(tmp_path / "nope.md"), date="2026-10-23",
                                    mtime_ns=1, size=1)
    with pytest.raises(RuntimeError):
        review_render.render_review(pick)


# ---------------------------------------------------------------- 8~9. 静态禁令


def _top_level_imports(path: Path) -> set:
    """模块顶层（含 try/except 块内）import 的顶层包名集合。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    mods: set = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    return mods


@pytest.mark.parametrize("path", [BACKEND_PY, RENDER_PY, SOURCE_PY, PAPER_PY, REVIEW_SIX_PY, REVIEW_LEDGER_PY],
                         ids=["backend", "render", "source", "paper", "review_six", "review_ledger"])
def test_no_forbidden_imports(path: Path) -> None:
    """AST 取真实 import：禁 sqlite3 / pymysql / common / core / xtquant / eltdx。"""
    mods = _top_level_imports(path)
    for banned in ("sqlite3", "pymysql", "psycopg", "common", "core",
                   "xtquant", "xtdata", "eltdx"):
        assert banned not in mods, "%s 不得 import %s（实际: %s）" % (path.name, banned, sorted(mods))


def _code_calls(path: Path) -> str:
    """源码里所有调用的点分名（拼成一段文本，交给 contract 的静态扫描器）。"""
    def dotted(node: Any) -> str:
        parts = []
        cur = node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        return ".".join(reversed(parts))

    tree = ast.parse(path.read_text(encoding="utf-8"))
    return "\n".join(dotted(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call))


@pytest.mark.parametrize("path", [BACKEND_PY, RENDER_PY, SOURCE_PY, PAPER_PY, REVIEW_SIX_PY, REVIEW_LEDGER_PY],
                         ids=["backend", "render", "source", "paper", "review_six", "review_ledger"])
def test_no_direct_db_or_quote_usage(path: Path) -> None:
    calls = _code_calls(path)
    assert find_forbidden_db_usage(calls) == []
    assert find_forbidden_quote_usage(calls) == []


# 写盘动作黑名单：与 tools/cutover_gate.py 的口径同源（open 写模式按上下文判）
_WRITE_TOKENS = (".write_text(", ".write_bytes(", ".mkdir(", ".touch(", ".unlink(",
                 ".rmdir(", "os.remove(", "os.unlink(", "os.rename(", "os.replace(",
                 "os.makedirs(", "shutil.", "json.dump(", ".to_sql(", ".to_csv(",
                 "subprocess.", "os.system(", "Popen(")


@pytest.mark.parametrize("path", [BACKEND_PY, RENDER_PY, SOURCE_PY, PAPER_PY, REVIEW_SIX_PY, REVIEW_LEDGER_PY],
                         ids=["backend", "render", "source", "paper", "review_six", "review_ledger"])
def test_backend_source_has_no_write_code(path: Path) -> None:
    """插件代码零写盘（`md2html.py` 例外，见下条用例的说明）。"""
    text = path.read_text(encoding="utf-8")
    hits = [tok for tok in _WRITE_TOKENS if tok in text]
    assert hits == [], "%s 出现写盘动作: %s" % (path.name, hits)
    # open 只允许读模式（"r" / 无 mode / encoding=...）
    import re
    assert not re.search(r"open\s*\([^)]{0,240}?,\s*[\"'](?:w|a|wb|ab|x|xb)[\"']", text), path.name


def test_md2html_frozen_interfaces_no_cli() -> None:
    """`md2html.py` 保留冻结接口；CLI `main()` 已剥离（插件不得有写盘代码）。"""
    md2html_py = PLUGIN_DIR / "md2html.py"
    text = md2html_py.read_text(encoding="utf-8")
    for frozen in ("def extract_title_and_meta(", "def colorize_td_symbols(",
                   "def apply_color_marks("):
        assert frozen in text, frozen
    # 插件侧不 import 也不调用 main（写盘代码只在 CLI 分支里）
    for path in (BACKEND_PY, RENDER_PY, SOURCE_PY, PAPER_PY):
        assert "main()" not in path.read_text(encoding="utf-8"), path.name


# ---------------------------------------------------------------- 10. 复盘旧图表档已退役
# `/api/review_chart.json` 已于第三阶段整链退役，不再注册路由。
def test_review_chart_route_retired() -> None:
    assert TestClient(app).get("/api/review_chart.json").status_code == 404


# ---------------------------------------------------------------- 11. 纸面单测（4.8）
# 口径照搬旧端 engine/tests/test_paper_sector_merge.py + test_review_api.py::PaperScopeCssTest；
# 全部只调纯函数（作用域化 / 合并表 / 管线），不读写生产目录、不启服务。

SCOPE = "#panel-review .rv-paper"


def _tbl(rows: int, cols: int, head=None) -> str:
    """构造与复盘 2.1 同构的 table-wrapper HTML 段。"""
    head = head or ["<th>h%d</th>" % i for i in range(cols)]
    trs = "\n".join(
        "<tr>" + "".join('<td class="lbl">r%dc%d</td>' % (r, c) for c in range(cols)) + "</tr>"
        for r in range(rows))
    return ('<div class="table-wrapper"><table>\n<thead>\n<tr>'
            + "".join(head) + "</tr>\n</thead>\n<tbody>\n" + trs + "\n</tbody>\n</table></div>")


def _doc(front_rows=10, back_rows=10, front_cols=5, back_cols=5, with_captions=True) -> str:
    cap1 = "<p><strong>领涨 TOP10（价格 pct）</strong></p>\n" if with_captions else ""
    cap2 = "<p><strong>领跌 BOTTOM10</strong></p>\n" if with_captions else ""
    return ("<h3>2.1 前排 / 退潮（L2 行业）</h3>\n"
            + cap1 + _tbl(front_rows, front_cols) + "\n"
            + cap2 + _tbl(back_rows, back_cols) + "\n"
            + '<p><strong>AMV 双轨 state = 多 的 L2</strong>：电池、小家电。</p>\n'
            + '<div class="quote"><p>结构性特征。</p></div>')


# ---- 11.1 CSS 作用域化六件套


def test_scope_css_rewrites_root_body_star() -> None:
    """`:root`/`body`/`*` 必须被重写成作用域形式，不残留裸选择器。"""
    raw = ":root{--x:1}\nbody{color:red}\n*{margin:0}\n.temp{color:blue}\n"
    out = review_paper._scope_css(raw, SCOPE)
    assert SCOPE + "{--x:1}" in out
    assert SCOPE + "{color:red}" in out
    assert SCOPE + " *{margin:0}" in out
    assert SCOPE + " .temp{color:blue}" in out
    assert review_paper._css_escaped_scope(out, SCOPE) is None


def test_scope_css_handles_media_and_drops_print() -> None:
    """@media(max-width) 内规则递归作用域化；@media print / @page 丢弃。"""
    raw = ("@media (max-width:760px){.brief{grid-template-columns:1fr}}\n"
           "@media print{.sheet{max-width:none}}\n@page{size:A4}\n")
    out = review_paper._scope_css(raw, SCOPE)
    assert "@media (max-width:760px){" in out
    assert SCOPE + " .brief" in out
    assert "print" not in out
    assert "@page" not in out
    assert review_paper._css_escaped_scope(out, SCOPE) is None


def test_scope_selectors_comma_and_paren_safe() -> None:
    """逗号多选择器逐条作用域；`:not(...)` 内逗号不误切。"""
    assert review_paper._scope_selectors(".a, .b:not(.c), .d", "#S") == \
        "#S .a, #S .b:not(.c), #S .d"


def test_css_escaped_scope_detects_bare_rule() -> None:
    """逃逸自检：裸 `body{` 必须被判为逃逸（防御层不被绕过）。"""
    assert review_paper._css_escaped_scope("body{color:red}", "#S") is not None


def test_strip_css_comments_keeps_string_literals() -> None:
    """注释被剥，但字符串字面量里的 /* 必须保留（旧端口径）。"""
    css = '/* 说明 */ .a{ content: "/* keep */"; }\n.b{x:1}'
    out = review_paper._strip_css_comments(css)
    assert "说明" not in out
    assert '"/* keep */"' in out
    assert ".b{x:1}" in out


def test_iter_css_rules_nested_and_string_safe() -> None:
    """顶层规则切分：@media 体整段交出、字符串内的花括号不参与配平。"""
    css = '@media (max-width:9px){.a{x:1}}\n.b{ content: "}"; }\n'
    rules = review_paper._iter_css_rules(css)
    assert [p.strip() for p, _ in rules] == ["@media (max-width:9px)", ".b"]
    assert rules[1][1].strip() == 'content: "}";'


def test_split_selectors_paren_safe() -> None:
    assert review_paper._split_selectors(".a, .b:not(.c,.d), .e") == \
        [".a", ".b:not(.c,.d)", ".e"]


def test_paper_shield_scoped_and_unified_width() -> None:
    """垫片：统一栏宽规则存在，且本身不逃逸作用域（自检口径与 _paper_scope_css 一致）。"""
    css = review_paper._PAPER_SHIELD
    assert "--rv-col" in css
    assert ".sec.sec--major" in css
    assert "rv-tb-merge" in css
    assert "tb-divide" in css
    assert review_paper._css_escaped_scope(css, SCOPE) is None


def test_paper_scope_css_real_source_is_scoped() -> None:
    """对 report.css 唯一源实派生：解析式自检全部规则带作用域，且确实做过作用域化。"""
    if not REPORT_CSS.exists():
        pytest.skip("report.css 不可用（环境缺唯一源）")
    review_paper.reset_css_cache()
    css = review_paper._paper_scope_css()
    assert css, "report.css 存在时派生结果不得为空"
    assert review_paper._css_escaped_scope(css, SCOPE) is None
    assert css.count(SCOPE) > 0
    assert "--rv-col" in css                       # 垫片已拼接
    assert Path(review_paper.REPORT_CSS_PATH) == REPORT_CSS   # 固定指向唯一源，不复制进插件


def test_paper_scope_css_cache_by_mtime_size(tmp_path: Path, monkeypatch) -> None:
    """派生缓存口径：(mtime_ns, size) 未变 → 复用；变更 → 重算。"""
    css_file = tmp_path / "report.css"
    css_file.write_text("body{color:red}\n", encoding="utf-8")
    monkeypatch.setattr(review_paper, "REPORT_CSS_PATH", str(css_file))
    review_paper.reset_css_cache()
    first = review_paper._paper_scope_css()
    assert SCOPE + "{color:red}" in first
    second = review_paper._paper_scope_css()
    assert second is first                          # 命中缓存（同一对象）
    css_file.write_text("body{color:red}\n.tmp{margin:0}\n", encoding="utf-8")
    third = review_paper._paper_scope_css()
    assert SCOPE + " .tmp{margin:0}" in third       # size 变化 → 重算


def test_paper_scope_css_missing_source_returns_empty(tmp_path: Path, monkeypatch) -> None:
    """唯一源缺失 → ""（调用方据此抛错降级，不静默给半成品纸面）。"""
    monkeypatch.setattr(review_paper, "REPORT_CSS_PATH", str(tmp_path / "nope.css"))
    review_paper.reset_css_cache()
    assert review_paper._paper_scope_css() == ""


# ---- 11.2 前排/退潮合并表


def test_merge_sector_front_back_happy() -> None:
    out = review_paper._merge_sector_front_back(_doc())
    assert 'class="rv-tb-merge"' in out
    assert out.count('<div class="table-wrapper">') == 1     # 两表被替换成一张
    assert out.count("<table>") == 0                         # 原裸 table 全没了
    assert '<tr class="tb-grp">' in out
    assert "前排·领涨 TOP10" in out and "退潮·领跌 BOTTOM10" in out
    assert 'colspan="5"' in out
    # 双栏体：10 行 × (左 5 + 右 5) = 每行 10 td
    import re
    body = re.search(r"<tbody>([\s\S]*?)</tbody>", out).group(1)
    trs = re.findall(r"<tr>([\s\S]*?)</tr>", body)
    assert len(trs) == 10
    for tr in trs:
        assert len(re.findall(r"<td", tr)) == 10
    # 中缝：右半第一列带 tb-divide，左半第一列不带
    tds = re.findall(r"<td[^>]*>", trs[0])
    assert "tb-divide" in tds[5]
    assert "tb-divide" not in tds[0]
    assert "tb-divide" not in tds[9]
    # 两个旧 caption 被吸收，不残留；其它内容原样
    assert "<p><strong>领涨 TOP10（价格 pct）</strong></p>" not in out
    assert "<p><strong>领跌 BOTTOM10</strong></p>" not in out
    assert "AMV 双轨 state = 多 的 L2" in out
    assert '<div class="quote"><p>结构性特征。</p></div>' in out


def test_merge_sector_front_back_passthrough_guards() -> None:
    """防御分支原样返回：无锚文本 / 缺后表 / 列数不等 / 行数差过大 / td 数与表头不齐。"""
    html = "<p>无关内容</p>" + _tbl(3, 5)
    assert review_paper._merge_sector_front_back(html) == html

    no_back = ("<p><strong>领涨 TOP10（价格 pct）</strong></p>\n" + _tbl(10, 5)
               + "\n<p><strong>领跌 BOTTOM10</strong></p>\n")
    assert review_paper._merge_sector_front_back(no_back) == no_back

    col_mismatch = _doc(front_cols=5, back_cols=4)
    assert review_paper._merge_sector_front_back(col_mismatch) == col_mismatch

    row_gap = _doc(front_rows=10, back_rows=3)      # 差 7 > 3
    assert review_paper._merge_sector_front_back(row_gap) == row_gap

    uneven = ('<div class="table-wrapper"><table>\n<thead>\n<tr>'
              + "".join("<th>h%d</th>" % i for i in range(5)) + "</tr>\n</thead>\n<tbody>\n"
              + "<tr>" + "".join("<td>c%d</td>" % i for i in range(4)) + "</tr>\n"
              + "<tr>" + "".join("<td>c%d</td>" % i for i in range(5)) + "</tr>\n"
              + "</tbody>\n</table></div>")
    uneven_html = ("<p><strong>领涨 TOP10（价格 pct）</strong></p>\n" + uneven
                   + "\n<p><strong>领跌 BOTTOM10</strong></p>\n" + uneven)
    assert review_paper._merge_sector_front_back(uneven_html) == uneven_html


def test_merge_sector_front_back_small_gap_fills_placeholder() -> None:
    """单侧缺行（差 ≤3）→ 合并 + `<td>—</td>` 占位（不编造数据、不错位）。"""
    out = review_paper._merge_sector_front_back(_doc(front_rows=10, back_rows=8))
    assert 'class="rv-tb-merge"' in out
    assert "<td>—</td>" in out


# ---- 11.3 纸面管线 / 渲染回调


def test_paper_pipeline_masthead_doc_footer(tmp_path: Path) -> None:
    """完整管线：masthead 含 mh-band、正文含 section（十节节奏）、footer 为 colophon。"""
    md = ("# 日复盘 2026-09-16（周三 · 测试）\n\n> 数据时点：x\n\n"
          "## 一、板块\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
    title, masthead, body, footer = review_paper._paper_pipeline(md, str(tmp_path))
    assert title
    assert "mh-band" in masthead
    assert "sec" in body
    assert "<main" not in body and "colophon" in footer


def test_paper_pipeline_inline_svg_keeps_figure_chart(tmp_path: Path) -> None:
    """纸面内联 SVG 必须保留 figure.chart 结构（§7.4），且不做 v6 的透明底改写。"""
    charts = tmp_path / "charts"
    charts.mkdir()
    (charts / "swimlane.svg").write_text(
        '<svg width="10" height="10"><rect width="10" height="10" fill="#FFFFFF"/>'
        '<circle r="1"/></svg>', encoding="utf-8")
    md = ("# 日复盘 2026-09-16（周三）\n\n> 数据时点：x\n\n"
          "## 一、板块\n\n![泳道图](charts/swimlane.svg)\n\n![缺失图](charts/nope.svg)\n")
    _title, _mh, body, _foot = review_paper._paper_pipeline(md, str(tmp_path))
    assert '<figure class="chart">' in body
    assert "<svg" in body                               # 内联成功（figure.chart 内直接是 svg）
    assert 'src="charts/swimlane.svg"' not in body      # 已替换成 <svg>，不再留 img
    assert 'fill="#FFFFFF"' in body                     # 纸面保留原暖白底（v6 才改透明）
    assert 'src="charts/nope.svg"' in body              # 读不到的图原样保留，不编造


def test_paper_pipeline_strips_script(tmp_path: Path) -> None:
    md = ("# 日复盘 2026-09-16（周三）\n\n> 数据时点：x\n\n"
          "## 一、板块\n\n<script>alert(1)</script>\n")
    _title, _mh, body, _foot = review_paper._paper_pipeline(md, str(tmp_path))
    assert "<script" not in body and "alert(1)" not in body


def test_render_paper_payload_keys(tmp_path: Path) -> None:
    """render_paper 载荷键与旧端 _paper_review_renderer 一致（10 键），paper=True。"""
    if not REPORT_CSS.exists():
        pytest.skip("report.css 唯一源不可用")
    p = tmp_path / "日复盘 2026-10-23.md"
    p.write_text("# 日复盘 2026-10-23（周五）\n\n> 数据时点：收盘\n\n## 一、板块\n\n正文。\n",
                 encoding="utf-8")
    pick = review_source.ReviewPick(path=str(p), date="2026-10-23",
                                    mtime_ns=p.stat().st_mtime_ns, size=p.stat().st_size)
    out = review_paper.render_paper(pick)
    assert set(out) == {"date", "file", "title", "html", "masthead", "footer",
                        "css", "paper", "mtime_ns", "charts"}
    assert out["paper"] is True
    assert out["date"] == "2026-10-23" and out["file"] == p.name
    assert out["charts"] == {"swimlane": None, "track": None}
    assert out["mtime_ns"] == pick.mtime_ns
    assert out["css"].strip() and SCOPE in out["css"]


def test_render_paper_raises_on_missing_file(tmp_path: Path) -> None:
    """MD 读不到 → RuntimeError（由 render_cached 捕获降级，不穿透成裸异常）。"""
    pick = review_source.ReviewPick(path=str(tmp_path / "nope.md"), date="2026-10-23",
                                    mtime_ns=1, size=1)
    with pytest.raises(RuntimeError):
        review_paper.render_paper(pick)


# ---- 11.4 纸面降噪展示变换（2026-11-23）


def test_transform_key_metrics_five_cards_and_guards() -> None:
    """〇、关键数：9 段转 5 卡，双口径并列、千分位上色、AMV 括号无 % 时不误占标签位。"""
    raw_p = (
        "<p><strong>关键数</strong>：AMV <strong>129,778.15 亿</strong>（<strong>+3.57%</strong>）"
        "｜MA10 <strong>137,514.04</strong>，低 <strong>7,735.89 亿（-5.63%）</strong>"
        "｜结构 <strong>空</strong>（第 7 天）｜个股多头 <strong>15.58%</strong>"
        "｜涨停 <strong>151</strong>（880006 全口径）／<strong>88</strong>（hithink 池）／跌停 <strong>7</strong>／连板 <strong>10</strong>"
        "｜两市 <strong>15,529 亿</strong>（<strong>+1,307 亿／+9.2%</strong>）｜全A <strong>4,658↑ / 783↓</strong>"
        "｜总仓上限 <strong>20%（94,719.34 元）</strong>，实盘 <strong>0 仓</strong></p>"
    )
    out = review_paper._transform_key_metrics(raw_p)
    assert 'class="rv-kpi-bar"' in out
    assert out.count('class="rv-kpi-item"') == 5
    assert "AMV 结构 · 广度" in out
    assert "/ 池" in out and "88" in out and "151" in out       # 双口径并列
    assert '<span class="rvp-up">+1,307 亿</span>' in out       # 千分位染色，且不用会撞名的 rv-pos
    assert 'class="rv-pos"' not in out                          # 禁与 frontend.js 持仓卡 .rv-pos 撞名

    # 守卫：括号内为 MA10（无 %/pp）时不误把 MA10 塞进涨跌标签位
    old_p = (
        "<p><strong>关键数</strong>：AMV 130,000 亿（MA10 135,000）｜结构 空（第 3 天）"
        "｜两市 14,000 亿（-500 亿／-3.4%）｜总仓上限 20%（9.47 万）</p>"
    )
    out_old = review_paper._transform_key_metrics(old_p)
    assert 'rv-kpi-tag">MA10' not in out_old
    assert "MA10 135,000" in out_old

    # 守卫：不足 4 段（如旧模板 3 段）原样回退
    short_p = "<p><strong>关键数</strong>：AMV 130,000 亿｜state 空｜闸门 20%</p>"
    assert review_paper._transform_key_metrics(short_p) == short_p


def test_transform_index_seesaw_and_time_matrix_guard() -> None:
    """0.3 指数表 → 零轴双向条（含昨收→今收 + 最低加粗标 + 折叠原表）；分时矩阵不被误吃。"""
    tbl = (
        '<div class="table-wrapper"><table><thead><tr>'
        '<th>指数</th><th>11-20 收盘</th><th>11-23 开盘</th><th>11-23 最低</th>'
        '<th>11-23 收盘</th><th>全天涨跌</th><th>日内振幅</th></tr></thead><tbody>'
        '<tr><td>上证50</td><td>2,785.92</td><td>2,767.91</td><td>2,734.17</td>'
        '<td>2,762.10</td><td>-0.86%</td><td>1.21%</td></tr>'
        '<tr><td>上证</td><td>3,533.79</td><td>3,503.52</td><td><strong>3,476.65</strong></td>'
        '<td>3,538.95</td><td>+0.15%</td><td>1.92%</td></tr>'
        '<tr><td>创业板</td><td>2,212.13</td><td>2,195.52</td><td>2,188.45</td>'
        '<td>2,280.20</td><td>+3.08%</td><td>4.94%</td></tr>'
        '</tbody></table></div>'
    )
    out = review_paper._transform_index_seesaw(tbl)
    assert 'class="rv-seesaw"' in out
    assert "2,785.92<i>→</i>2,762.10" in out            # 昨收 → 今收
    assert "低 3,476.65" in out                         # 破位最低价标签
    assert '<details class="rv-fold-tbl">' in out       # 原表折叠零丢失
    assert out.index("<b>上证50") < out.index("<b>上证<span") < out.index("<b>创业板")

    # 守卫：分时矩阵表（≥3 个 HH:MM 列）即使出现「15:00 收盘」也不被误吃
    tmat = (
        '<div class="table-wrapper"><table><thead><tr>'
        '<th>指数</th><th>14:15</th><th>14:30</th><th>14:45</th><th>15:00 收盘</th><th>涨跌</th>'
        '</tr></thead><tbody>'
        '<tr><td>上证50</td><td>-1.7</td><td>-1.1</td><td>-0.5</td><td>0.45</td><td>+0.45%</td></tr>'
        '<tr><td>沪深300</td><td>-1.8</td><td>-1.5</td><td>-1.2</td><td>-0.76</td><td>-0.76%</td></tr>'
        '<tr><td>创业板</td><td>-2.4</td><td>-2.6</td><td>-2.8</td><td>-3.54</td><td>-3.54%</td></tr>'
        '</tbody></table></div>'
    )
    assert review_paper._transform_index_seesaw(tmat) == tmat


def test_transform_appendix_six_units_yoy_and_coloring() -> None:
    """附录 A 六格：强共振显示「家」非「板」、保留环比「6（昨 4）」、剔除「残差」着色、兼容带单位表头。"""
    sec = (
        '<section class="sec sec--minor tone-note"><h2 class="sec-h">'
        '<span class="s-t">附录 A、六格判据与明细</span><span class="s-rule"></span></h2>'
        '<div class="table-wrapper"><table><thead><tr>'
        '<th>格</th><th>判据</th><th>命中数</th><th>排序</th></tr></thead><tbody>'
        '<tr><td>持续吸金</td><td>d1&gt;0</td><td><strong>6</strong>（昨 4）</td><td>d5 降序</td></tr>'
        '<tr><td>冷门背离</td><td>pct&lt;1%</td><td>0</td><td>d5 降序</td></tr>'
        '<tr><td>强共振</td><td>涨停&gt;0</td><td>24</td><td>d1</td></tr>'
        '<tr><td>涨停集中</td><td>HHI</td><td>0.0496（5 日均 0.0661）</td><td>—</td></tr>'
        '</tbody></table></div>'
        '<p><strong>持续吸金（6）</strong></p>'
        '<div class="table-wrapper"><table><thead><tr>'
        '<th>板块</th><th>pct(%)</th><th>d1(pp)</th><th>d5(pp)</th><th>残差</th></tr></thead><tbody>'
        '<tr><td>元件</td><td>+5.22</td><td>+0.122</td><td>+0.298</td><td>+1.25</td></tr>'
        '</tbody></table></div>'
        '<p><strong>强共振（前 5，共 24）</strong></p>'
        '<div class="table-wrapper"><table><thead><tr>'
        '<th>板块</th><th>pct</th><th>d1</th><th>d5</th><th>state</th><th>涨停家数</th></tr></thead><tbody>'
        '<tr><td>元件</td><td>+5.22</td><td>+0.122</td><td>+0.298</td><td>多</td><td>5</td></tr>'
        '<tr><td>自动化设备</td><td>+6.65</td><td>+0.107</td><td>-0.062</td><td>空</td><td>3</td></tr>'
        '</tbody></table></div>'
        '<p><strong>涨停集中</strong>：涨停 88 家（hithink 池），前三 通用设备 12 / 汽车零部件 8（合计 20 家）；'
        '首板 78 家（88.6%）、2 板 8 家；HHI 0.0496，近 5 日均 0.0661，低于均值 = 更分散。</p>'
        '<p><strong>HHI 近 5 日</strong>：11-17 0.0571｜11-18 0.0737｜11-19 0.0592｜11-20 0.0911｜11-23 0.0496</p>'
        '</section>'
    )
    out = review_paper._transform_appendix_six(sec)
    assert 'class="rv-psix"' in out
    assert "5 家" in out and "5板" not in out              # 涨停家数，不是连板
    assert "未转多" in out                                 # 强共振空头标识
    assert "6（昨 4）" in out                              # 环比不被分格标题覆盖
    assert "88.6%" in out and "88 家（hithink 池）" in out  # 涨停集中可见层补齐
    assert "<svg" in out and "虚线" in out                  # 有柱图时含虚线说明
    assert 'class="rvp-up">+5.22</td>' in out             # 带单位后缀表头正常染色（不用 rv-pos）
    assert 'class="rv-pos"' not in out                     # 禁与 frontend.js 持仓卡撞名
    assert '<td>+1.25</td>' in out                        # 统计量「残差」不染色
    assert "今日无命中" not in out                         # 0 命中不与右上角复读


def test_global_layout_helpers_evidence_kv_and_pills() -> None:
    """全局排版辅助：证据格小卡 / 2 列键值表转横向条 / 裁决与基准情景语义标记。"""
    ev = (
        "<ul><li><strong>板块标签</strong>：元件、贵金属</li>"
        "<li><strong>依据</strong>：d1 +0.122</li>"
        "<li><strong>动作</strong>：只看元件</li></ul>"
    )
    ev_out = review_paper._transform_evidence_lists(ev)
    assert 'class="rvp-ev-card"' in ev_out and "is-tags" in ev_out and "is-act" in ev_out

    kv = (
        '<div class="table-wrapper"><table><thead><tr><th>项</th><th>值</th></tr></thead>'
        '<tbody><tr><td>持仓</td><td>无</td></tr><tr><td>闸门</td><td>20%</td></tr></tbody></table></div>'
    )
    kv_out = review_paper._transform_kv_tables(kv)
    assert 'class="rvp-kv-strip"' in kv_out and kv_out.count('class="rvp-kv-cell"') == 2

    st = (
        '<div class="table-wrapper"><table><thead><tr><th>代码</th><th>裁决</th></tr></thead>'
        '<tbody><tr><td>002008.SZ</td><td><strong>收紧</strong></td></tr>'
        '<tr><td>600732.SH</td><td><strong>撤出</strong></td></tr></tbody></table></div>'
    )
    st_out = review_paper._enhance_semantic_tables(st)
    assert "rvp-pill-gold" in st_out and "rvp-pill-red" in st_out


def test_prose_wall_transforms_q3_fund_and_news() -> None:
    """文字墙三件套：三问核销/学到的分层卡、0.2 资金主体三层+四档条、消息面驱动卡+盘后双列卡。"""
    q3 = (
        '<div class="quote"><p><strong>今日新挂（明日到期）</strong>：<strong>H20261123-1</strong> A；'
        '<strong>H20261123-2</strong> B。</p>'
        '<p><strong>昨日核销（1 命中、1 未命中）</strong>\n'
        '- <strong>H20261120-1「甲」→ ✅ 命中。</strong> 原因甲。\n'
        '- <strong>H20261120-2「乙」→ ❌ 未命中。</strong> 原因乙。</p>'
        '<p><strong>今天真正学到的（两条）</strong>\n'
        '1. <strong>结论一。</strong> 展开一。\n'
        '2. <strong>结论二。</strong> 展开二。</p></div>'
    )
    q3_out = review_paper._transform_q3_ledger(q3)
    assert 'class="rvp-ledger"' in q3_out
    assert q3_out.count('class="rvp-hang-card"') == 2
    assert "is-hit" in q3_out and "is-miss" in q3_out
    assert q3_out.count('class="rvp-learn-card"') == 2

    fund = (
        "<h3>0.2 资金主体三层：谁在动手</h3><ul>"
        "<li><strong>宽基 ETF 份额</strong>：净申购 <strong>+90.47 亿份</strong>。</li>"
        "<li><strong>读法</strong>：市场自己的钱。</li>"
        "<li><strong>两融</strong>：融资余额 <strong>21,508.6 亿（T-1）</strong>、日变 <strong>-418.81 亿</strong>。</li>"
        "<li><strong>散户 vs 主力</strong>：超大单 <strong>+284.1</strong>、大单 <strong>+13.3</strong>、"
        "中单 <strong>-183.8</strong>、小单 <strong>-113.7</strong> → <strong>主力净 +297.4 亿</strong>、"
        "<strong>散户净 -297.5 亿</strong>。</li></ul>"
    )
    fund_out = review_paper._transform_fund_layers(fund)
    assert fund_out.count('class="rvp-fund-card ') == 3
    assert 'class="rvp-tiers"' in fund_out and "+284.1 亿" in fund_out and "+13.3 亿" in fund_out

    news = (
        '<section class="sec sec--minor tone-news"><p><strong>核心驱动（今日）</strong></p><ul>'
        '<li><p><strong>融资保证金（100%→80%）</strong> → 传导链：利好券商 → 资金验证：证券没认账。</p></li>'
        '</ul><p><strong>盘后增量</strong></p><ul>'
        '<li><strong>两融</strong>：单日 -418.81 亿</li>'
        '<li><strong>盘后公告</strong>：回购潮</li></ul></section>'
    )
    news_out = review_paper._transform_news_section(news)
    assert 'class="rvp-news-card"' in news_out and "传导链" in news_out and "资金验证" in news_out
    assert "融资保证金（100%→80%）" in news_out               # 标题内箭头不被误劈
    assert news_out.count('class="rvp-post-card"') == 2

    wc = (
        '<section class="sec sec--minor tone-watch"><ol>'
        '<li>⭐ <strong>上证 3476.65</strong>：破位看宽基量。</li>'
        '<li><strong>元件 d1</strong>：续正确认主线。</li></ol></section>'
        '<section class="sec sec--minor tone-check"><ol>'
        '<li><strong>⚠ 主链故障</strong>：补跑修复。</li>'
        '<li><strong>今日新增认识</strong>：d5 先于 d1。</li></ol></section>'
    )
    wc_out = review_paper._transform_watch_and_check(wc)
    assert 'class="rvp-watch-card is-star"' in wc_out and "核心开关" in wc_out
    assert 'class="rvp-check-card is-err"' in wc_out and 'class="rvp-check-card is-note"' in wc_out

    # 回归 P0：消息面多 <strong> 不跨标签截断 + 「没有认账」不极性反转为资金认账 + 利好兑现
    news_p0 = (
        '<section class="sec sec--minor tone-news"><p><strong>核心驱动</strong>——按影响</p><ul>'
        '<li><p><strong>AI 应用发布</strong>（路透）\n → 议题：商业化\n → <strong>三方压预期</strong>：AI 链暴跌，没有认账。</p></li>'
        '<li><p><strong>存储涨价</strong> → 传导链：利好 → 资金验证：利好彻底兑现。</p></li>'
        '</ul></section>'
    )
    p0_out = review_paper._transform_news_section(news_p0)
    assert p0_out.count("<strong>") == p0_out.count("</strong>")
    assert "资金认账" not in p0_out and "未认账" in p0_out and "利好兑现" in p0_out

    # 回归 P1：ETF 净赎回不硬标「净申购」+ 小单接刀 + 第七节 <ul> 兼容 + 裁决带理由前缀
    fund_p1 = (
        "<p><strong>资金主体三层</strong>：</p><ul>"
        "<li><p><strong>宽基 ETF 份额</strong>：净申赎 <strong>-45.2 亿份</strong>。</p></li>"
        "<li><p><strong>尾盘 30 分钟结构</strong>：头部集中。</p></li>"
        "<li><p><strong>散户 vs 主力</strong>：超大单 -10、大单 -20、中单 -5、小单 +35 → 主力净 -30 亿；小单接刀 +35 亿。</p></li>"
        "</ul>"
    )
    f_out = review_paper._transform_fund_layers(fund_p1)
    assert "净赎回" in f_out and "净申购" not in f_out
    assert "小单" in f_out and "尾盘 30 分钟结构" in f_out

    chk_ul = '<section class="sec sec--minor tone-check"><ul><li><strong>缺口</strong>：快讯缺失</li><li>裸文本一项</li></ul></section>'
    c_out = review_paper._transform_watch_and_check(chk_ul)
    assert c_out.count('class="rvp-check-card') == 2

    ver_pre = (
        '<div class="table-wrapper"><table><thead><tr><th>标的</th><th>裁决</th></tr></thead>'
        '<tbody><tr><td>A</td><td><strong>收紧</strong> — 贴线撤</td></tr></tbody></table></div>'
    )
    vp_out = review_paper._enhance_semantic_tables(ver_pre)
    assert "rvp-pill-gold" in vp_out and "贴线撤" in vp_out


def test_paper_v2_editorial_layout_real_1210() -> None:
    """2026-12-10 纸面版视觉重构全链回归：首屏英雄区提升、三问台账卡片、做/不做/验剥离、消息面卡片、缺口分组、附录 A 零孤儿。"""
    md_path = core_paths.WS / "夏天-activity" / "每日复盘" / "日复盘 2026-12-10.md"
    if not md_path.exists() or not REPORT_CSS.exists():
        pytest.skip("2026-12-10 复盘 MD 或 report.css 不可用")
    st = md_path.stat()
    pick = review_source.ReviewPick(path=str(md_path), date="2026-12-10",
                                    mtime_ns=st.st_mtime_ns, size=st.st_size)
    out = review_paper.render_paper(pick)
    h = out["html"]
    # 1. 首屏英雄结论区提升至首个 <section 之前，三件事拆为编号列表，div 严格配平
    assert 'class="rvp-hero"' in h
    assert h.index('class="rvp-hero"') < h.index("<section")
    assert 'class="rvp-tri-list"' in h and h.count('class="rvp-tri-no"') == 3
    assert h.count("<div") == h.count("</div>")
    # 2. 三问台账（新挂3 + 核销3 + 学到的3）不再降级为灰字 meta，全部卡片化
    assert 'class="rvp-ledger"' in h
    assert h.count('class="rvp-hang-card"') == 3
    assert h.count('class="rvp-ver-card is-hit"') == 3
    assert h.count('class="rvp-learn-card"') == 3
    # 3. 章节重/轻节奏恢复（三问/AMV/主线预警/情景为重节，缺口为 tone-check）
    assert "sec--major tone-q3" in h
    assert "sec--major tone-temp" in h
    assert "sec--major tone-sector" in h
    assert "sec--minor tone-check" in h
    # 4. 关键数 Bento data-n="5" + 不折行分组
    assert 'class="rv-kpi-bar" data-n="5"' in h
    assert 'data-tone="bear"' in h
    # 5. 资金主体三层剥离「做/不做/验」成独立三列操作纪律带，且行内读法独立成行
    assert 'class="rvp-act-strip"' in h and h.count('class="rvp-act-card ') == 3
    assert 'class="rvp-fund-row is-read"' in h
    # 6. 消息面驱动卡片化 + 份额验证着色 + 盘后增量双列网格
    assert h.count('class="rvp-news-card"') >= 5
    assert "份额验证" in h and 'class="rvp-post-grid"' in h and h.count('class="rvp-post-card"') >= 3
    # 7. 七、缺口与存疑分组卡片化
    assert 'class="rvp-check-grp-hd' in h and h.count('class="rvp-check-card') >= 5
    # 8. 附录 A 吞并 0 命中孤儿标题，且第 6 格显示 HHI 0.0406
    assert "<p><strong>冷门背离（0）</strong></p>" not in h
    assert "<p><strong>共振流出（0）</strong></p>" not in h
    assert "HHI 0.0406" in h
