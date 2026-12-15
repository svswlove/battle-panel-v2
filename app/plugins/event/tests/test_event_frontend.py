# -*- coding: utf-8 -*-
"""event 双模工作台前端静态与行为契约测试（只读扫描 + Node 单测）。

覆盖：
  · 模块拆分：frontend.js + frontend/{css,helpers,news_view,timeline_view}.js，单文件 <= 600 行，零 .bak
  · 原生 ES module、只做本地相对 import、import 期零 DOM 副作用、零裸 fetch、零写盘/子进程禁令
  · 100% 使用 themes.css / shell.css 语义变量（零裸 #hex / rgb / rgba），接入 .pv-card / .card 兼容 shell_fx
  · Tab 1（默认激活）「今日快讯」：只读复用 /api/p/news/meta 与 /api/p/news/list，四视图芯片、关键词过滤、
    数据截至、定时自动刷新（refreshEvery）、关联个股 data-open-kline 跳 K 线
  · Tab 2「事件时间轴」：只读消费 /data（event_ledger），四态过滤、节点间隔「间隔 / 约 N 天」、月精度标识、
    安静事件(>90天)沉底折叠、4 种节点类型、关联标的 data-open-kline
  · 后端契约铁律：event/backend.py 保持只读 event_ledger，不碰 news.db
  · Node 语法校验与 JSDOM 交互测试全部通过
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parents[1]
FRONTEND_JS = PLUGIN_DIR / "frontend.js"
FRONTEND_SUB_DIR = PLUGIN_DIR / "frontend"
BACKEND_PY = PLUGIN_DIR / "backend.py"
MANIFEST = PLUGIN_DIR / "plugin.json"
PROJECT = PLUGIN_DIR.parents[2]
WEB_DIR = PROJECT / "app" / "web"
SHELL_NAV = WEB_DIR / "shell_nav.js"
NEWS_FE = PROJECT / "app" / "plugins" / "news" / "frontend.js"
NODE_TEST_FILE = PLUGIN_DIR / "tests" / "js" / "event_frontend.test.mjs"

EXPECTED_SUBMODULES = ("css.js", "helpers.js", "news_view.js", "timeline_view.js")

BANNED = (
    ".write_text(", ".write_bytes(", ".mkdir(", ".touch(", ".unlink(", ".rmdir(", ".symlink_to(",
    "os.remove(", "os.unlink(", "os.rename(", "os.replace(", "os.makedirs(", "shutil.rmtree(",
    "shutil.move(", "shutil.copy", "json.dump(", ".to_sql(", ".to_csv(", ".to_parquet(",
    "INSERT INTO", "INSERT OR", "UPDATE ", "DELETE FROM", "DROP TABLE", "CREATE TABLE",
    "requests.post", "requests.put", "requests.delete", "requests.patch",
    "urllib.request.urlopen", "httpx.post", "httpx.put", "subprocess.", "os.system(", "os.popen(",
    "Popen(",
)
OPEN_WRITE_RE = re.compile(r"""open\s*\([^)]{0,240}?,\s*["'](?:w|a|wb|ab|x|xb)["']""")


def _all_js_files() -> list:
    files = [FRONTEND_JS]
    if FRONTEND_SUB_DIR.exists():
        files.extend(sorted(FRONTEND_SUB_DIR.glob("*.js")))
    return files


def _entry_src() -> str:
    return FRONTEND_JS.read_text(encoding="utf-8")


def _all_src() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in _all_js_files())


def _css_src() -> str:
    return (FRONTEND_SUB_DIR / "css.js").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 模块结构 / 行数 / import 纪律


def test_submodules_present_and_within_600_lines() -> None:
    for name in EXPECTED_SUBMODULES:
        p = FRONTEND_SUB_DIR / name
        assert p.exists(), "缺少子模块：%s" % p
    for p in _all_js_files():
        lines = len(p.read_text(encoding="utf-8").splitlines())
        assert lines <= 600, "%s 超过 600 行上限：%d" % (p.name, lines)
    baks = list(PLUGIN_DIR.rglob("*.bak"))
    assert not baks, "插件目录不允许存在 .bak 文件：%s" % baks


def test_only_local_relative_imports() -> None:
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        for m in re.finditer(r"^\s*import\s+[\s\S]*?from\s+['\"]([^'\"]+)['\"]", src, re.M):
            spec = m.group(1)
            assert spec.startswith("./"), "%s 出现非本地相对 import：%s" % (p.name, spec)
            assert ".." not in spec, "%s 禁止越界相对 import：%s" % (p.name, spec)


def test_no_top_level_dom_side_effects() -> None:
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        assert not re.search(r"^(?:if\s*\([^)]*\bdocument\b|document\.)", src, re.M), (
            "%s 存在顶层 DOM 副作用语句" % p.name
        )
    assert "ensureEventCss();" in _entry_src()


# ---------------------------------------------------------------- 主题 / 零裸色 / shell_fx


def test_no_raw_hex_or_rgb_colors() -> None:
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        hex_found = re.findall(r"#[0-9a-fA-F]{3,8}\b", src)
        assert not hex_found, "%s 出现裸 hex 色值：%s" % (p.name, hex_found[:8])
        rgb_found = re.findall(r"rgba?\([^)]*\)", src, re.I)
        assert not rgb_found, "%s 出现裸 rgb/rgba 色值：%s" % (p.name, rgb_found[:8])


def test_uses_defined_theme_tokens_and_shell_fx_classes() -> None:
    tokens = set(re.findall(r"(--[a-z0-9-]+)\s*:", (WEB_DIR / "themes.css").read_text(encoding="utf-8")))
    tokens |= set(re.findall(r"(--[a-z0-9-]+)\s*:", (WEB_DIR / "shell.css").read_text(encoding="utf-8")))
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        used = {t for t, fb in re.findall(r"var\((--[a-z0-9-]+)(\s*,)?", src) if not fb}
        missing = sorted(t for t in used if t not in tokens)
        assert not missing, "%s 引用未定义主题变量：%s" % (p.name, missing)

    all_src = _all_src()
    for marker in (
        "pv-card", "card", "tabular-nums",
        'html[data-userfx="off"]', "prefers-reduced-motion",
        "var(--accent)", "var(--card)", "var(--card2)", "var(--dim)",
    ):
        assert marker in all_src, "缺少主题/动效/卡片接入标记：%s" % marker


def test_style_injected_once() -> None:
    css_src = _css_src()
    assert "event-card-css" in css_src
    assert "doc.getElementById(EVENT_STYLE_ID)" in css_src, "样式注入必须做 id 判重"


# ---------------------------------------------------------------- 安全与数据边界


def test_no_write_or_subprocess_tokens() -> None:
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        hits = [t for t in BANNED if t in src]
        assert not hits, "%s 命中门禁禁令：%s" % (p.name, hits)
        assert not OPEN_WRITE_RE.search(src)
        assert "fetch(" not in src, "%s 只走 ctx.api.get，不裸 fetch" % p.name


def test_backend_remains_event_ledger_only() -> None:
    src = BACKEND_PY.read_text(encoding="utf-8")
    assert "news.db" not in src
    assert "sqlite3" not in src
    assert "db_read" not in src
    assert '@router.get("/data")' in src


# ---------------------------------------------------------------- 双模工作台契约


def test_news_tab_contract_markers() -> None:
    src = _all_src()
    assert "/api/p/news/meta" in src
    assert "/api/p/news/list" in src
    for label in ("今日快讯", "必看", "跟我有关", "可交易", "全部", "数据截至", "自动刷新", "仅读本地库", "抓取最新"):
        assert label in src, "Tab 1 缺少契约元素：%s" % label
    assert "/api/news/ingest" in src
    assert "ev-modal-scrim" in src and "ev-modal-card" in src
    assert "refreshEvery:" in _entry_src()
    assert "refresh(" in _entry_src()
    assert "unmount(" in _entry_src()
    assert "data-open-kline" in src


def test_timeline_tab_contract_markers() -> None:
    src = _all_src()
    assert "ctx.api.get('/data')" in src
    for label in ("事件时间轴", "发酵中", "待观察", "已落地", "已消退"):
        assert label in src, "Tab 2 缺少状态或标签：%s" % label
    assert "ev-gap-txt" in src, "相邻节点间隔必须显式渲染"
    assert "间隔 " in src
    assert "约 " in src
    assert "ev-detail" in src and "hidden" in src, "节点点击展开详情"
    assert "t-policy" in src and "t-industry" in src and "t-company" in src and "t-market" in src
    assert "linear-gradient(90deg,var(--fg-strong) 0 50%,transparent 50% 100%)" in src, "产业=半实心"
    assert ".ev-item.quiet" in src and "安静" in src and "90 天" in src
    assert "data-open-kline" in src
    assert "data.today" in src, "「距今」必须用后端下发的 today"


def test_manifest_and_nav_contracts() -> None:
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert m["id"] == "event"
    assert m["data"]["text"] == ["event_ledger"]
    assert m["data"]["write"] == []
    card = m["frontend"]["cards"][0]
    assert card["id"] == "event.main" and card["title"] == "事件" and card["order"] == 17

    shell_src = SHELL_NAV.read_text(encoding="utf-8")
    assert shell_src.count("event::event.main") == 1, "NAV 只应有一行，拆卸时删这一行"
    i_event = shell_src.index("event::event.main")
    i_intraday = shell_src.index("intraday::intraday.main")
    i_sector = shell_src.index("sector::sector.board")
    assert i_intraday < i_event < i_sector, "「事件」必须排在「盘中」之后、「板块」之前"
    assert "label: '事件'" in shell_src
    assert "subTabs:" in shell_src[i_intraday:i_event], "「事件」应作为 subTabs 归属「盘中」复合组"

    news_src = NEWS_FE.read_text(encoding="utf-8")
    assert 'data-mode="timeline"' not in news_src
    assert "时间轴" not in news_src


# ---------------------------------------------------------------- Node 语法与 JSDOM 单测


def test_js_syntax_valid_with_node() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js 未安装，跳过 node --check")
    for p in _all_js_files() + [NODE_TEST_FILE]:
        res = subprocess.run([node_bin, "--check", str(p)], capture_output=True, text=True)
        assert res.returncode == 0, "%s 语法检查失败:\n%s" % (p.name, res.stderr)


def test_node_unit_tests_pass() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js 未安装，跳过 node --test")
    assert NODE_TEST_FILE.exists()
    res = subprocess.run(
        [node_bin, "--test", str(NODE_TEST_FILE)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert res.returncode == 0, "Node 单测失败:\n%s\n%s" % (res.stdout, res.stderr)
