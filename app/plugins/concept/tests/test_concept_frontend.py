# -*- coding: utf-8 -*-
"""concept 卡片现代主从视图前端静态、主题契约与 Node 单测守门（只读，不跑浏览器）。

覆盖：
  · 模块拆分：frontend.js + frontend/{css,helpers,list,detail}.js，单文件 <= 600 行，零 .bak
  · 原生 ES module、只做本地相对 import、import 期零 DOM 副作用、零裸 fetch、零写盘/子进程禁令
  · 100% themes.css / shell.css 语义变量（零裸 #hex / rgb / rgba），接入 .pv-card / .card 兼容 shell_fx
  · 现代主从分栏（左/上可检索概念热度卡列表 + 右/下概念跟踪详情分栏）
  · 成分股交互芯片/迷你卡（data-open-kline + _klineList + panel:open-kline 多股并列透传）、板块 data-open-amv
  · 后端 Python 零改动，manifest 契约与 Node .mjs 单测全部通过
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
MANIFEST = PLUGIN_DIR / "plugin.json"
PROJECT = PLUGIN_DIR.parents[2]
WEB_DIR = PROJECT / "app" / "web"
NODE_TEST_FILE = PLUGIN_DIR / "tests" / "js" / "concept_frontend.test.mjs"
HARNESS_FILE = PLUGIN_DIR / "tests" / "harness_chip_click.mjs"

EXPECTED_SUBMODULES = ("css.js", "detail.js", "helpers.js", "list.js")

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

OLD_VIEWS = [["active", "活跃"], ["watch", "观察池"], ["chain", "链位"], ["archived", "已归档"]]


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


def _manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 模块化 / 行数 / import 纪律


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
    assert "ensureConceptCss();" in _entry_src()


# ---------------------------------------------------------------- 主题 / 零裸色 / shell_fx


def test_no_raw_hex_or_rgb_colors() -> None:
    """CSS/JS 严禁裸 #hex / rgb() / rgba()，100% 走 themes.css 语义变量。"""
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
        "var(--up)", "var(--down)", "var(--warn)", "var(--accent)",
        "var(--card)", "var(--card2)", "var(--line-soft)", "var(--radius-md)",
    ):
        assert marker in all_src, "缺少主题/动效/卡片接入标记：%s" % marker


def test_style_injected_once_and_idempotent() -> None:
    css_src = _css_src()
    assert "concept-card-css" in css_src
    assert "doc.getElementById(CONCEPT_STYLE_ID)" in css_src, "样式注入必须做 id 判重"
    assert not re.search(r"\.card\s*\{", css_src), "不得改写 shell 的 .card 规则"
    assert "scrollbar-color" not in css_src, "不得私写 scrollbar-color，需继承全站 base_craft.css --sb-thumb"
    assert "transition:width" not in css_src.replace(" ", ""), ".cp-heat-fill 严禁对 width 做过渡"
    assert "transform-origin:left center" in css_src and "transition:transform" in css_src
    assert ".cp-body{container-type:inline-size" in css_src
    assert "@container (max-width:960px)" in css_src and ".cp-split{" in css_src and ".cp-flow{" in css_src
    for rem_s in re.findall(r"font-size:\s*([0-9.]+)rem", css_src):
        assert float(rem_s) >= 0.6875, f"concept 存在低于 0.6875rem(11px) 的超微字号: {rem_s}rem"


# ---------------------------------------------------------------- 写盘 / 依赖 / 端点


def test_no_write_or_subprocess_tokens() -> None:
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        hits = [t for t in BANNED if t in src]
        assert not hits, "%s 命中门禁禁令：%s" % (p.name, hits)
        assert not OPEN_WRITE_RE.search(src), "%s 出现 open(...,'w') 写模式" % p.name
        assert "fetch(" not in src, "%s 只走 ctx.api.get，不裸 fetch" % p.name
        assert not re.search(r"(^|\s)(?:window|globalThis)\.[A-Za-z_$]+\s*=", src)


def test_endpoints_are_absolute_old_names() -> None:
    """concept 插件 mount=root：路径与旧端同名，必须用绝对 /api/ 前缀（shell 不拼前缀）。"""
    src = _all_src()
    calls = re.findall(r"""api\.get\(\s*['"]([^'"]+)['"]""", src)
    assert calls, "找不到任何 api.get 调用"
    for path in calls:
        assert path.startswith("/api/"), "root 插件读端点必须用绝对 /api/ 路径：%s" % path
        assert not path.startswith("http"), "不得直连旧端：%s" % path
    assert "/api/concept.json" in calls
    assert any("?slug=" in c for c in calls), "详情端点必须带 slug 参数"
    assert "api.post(" not in src, "本卡只读，不应有写端点"
    assert "encodeURIComponent(slug)" in src, "slug 必须 encodeURIComponent（中文目录名）"


# ---------------------------------------------------------------- 现代主从视图与交互契约


def test_views_and_master_detail_markers() -> None:
    helpers_src = (FRONTEND_SUB_DIR / "helpers.js").read_text(encoding="utf-8")
    for key, label in OLD_VIEWS:
        assert f"['{key}', '{label}']" in helpers_src, "缺少视图声明：%s/%s" % (key, label)

    all_src = _all_src()
    for marker in (
        "cp-split",
        "cp-master",
        "cp-detail",
        "cp-mcard",
        "cp-heat-track",
        "cp-heat-fill",
        "cp-stk-mini",
        "cp-md",
        "md-table-wrap",
        "data-cptab=",
        "data-cpfilter=",
        "data-cpselect=",
        "data-cplayout=",
        "is-grid",
        "repeat(auto-fill,minmax(300px,1fr))",
        "open-kline-pool",
        "panel:open-kline",
        "forceMode: 'compare'",
        "forcePeriod: 'd'",
        "_klineList",
        "data-open-kline",
        "data-open-amv",
        "题材图谱 · 产业链追踪",
        'data-k="scope"',
        'data-k="chain-flow"',
        "resolveIncomingConceptArgs",
    ):
        assert marker in all_src, "缺少主从视图/交互契约标识：%s" % marker


def test_placeholder_click_guard_precedes_selection() -> None:
    """卡内点 [data-open-kline]/[data-open-amv] 不得被主从卡片选中委托抢走。"""
    src = _entry_src()
    assert "data-open-kline" in src and "data-open-amv" in src
    guard = "t.closest('[data-open-kline],[data-open-amv]')"
    assert guard in src
    assert src.index(guard) < src.index("t.closest('.cp-mcard[data-cpselect]')")
    assert re.search(re.escape(guard) + r"\)\s*return;", src)


def test_detail_html_and_error_states() -> None:
    all_src = _all_src()
    assert '<div class="cp-md">' in all_src
    assert "概念跟踪笔记加载中…" in all_src
    assert "retry-detail" in all_src
    assert "cp-guide" in all_src
    assert "cp-chip-off" in all_src


# ---------------------------------------------------------------- 刷新与生命周期纪律


def test_refresh_and_unmount_contract() -> None:
    src = _entry_src()
    assert not re.search(r"^\s*refreshEvery\s*:", src, re.M), "本卡不应声明 refreshEvery"
    assert "async refresh()" in src
    assert "async unmount()" in src
    assert "S.alive = false" in src
    assert "this._cp = null" in src
    assert "if (S.html[key] === html) return false;" in src


# ---------------------------------------------------------------- manifest & Node 测试执行


def test_manifest_and_card_match() -> None:
    data = _manifest()
    assert data["version"] == "0.2.0"
    assert data["frontend"]["module"] == "frontend.js"
    cards = data["frontend"]["cards"]
    assert [c["id"] for c in cards] == ["concept.main"]
    assert cards[0]["slot"] == "main"
    assert cards[0]["title"] == "概念追踪"
    assert data["backend"]["mount"] == "root"
    assert data["backend"]["entry"] == "register"
    assert data["data"]["text"] == ["concept_tracking", "event_ledger"]
    assert data["data"]["panel"] == ["amv_mainline_v3_latest", "amv_mainline_latest"]
    assert data["data"]["json"] == ["stock_names"]
    assert data["data"]["read"] == ["ths_board.db"]
    assert data["data"]["write"] == []

    src = _entry_src()
    assert "export default" in src
    assert re.search(r"id:\s*'concept\.main'", src)


def test_js_syntax_valid_with_node() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js 未安装，跳过 node --check")
    for p in _all_js_files() + [NODE_TEST_FILE, HARNESS_FILE]:
        res = subprocess.run([node_bin, "--check", str(p)], capture_output=True, text=True)
        assert res.returncode == 0, "%s 语法检查失败:\n%s" % (p.name, res.stderr)


def test_node_unit_tests_and_harness_pass() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js 未安装，跳过 Node 单测")
    for cmd in ([node_bin, "--test", str(NODE_TEST_FILE)], [node_bin, str(HARNESS_FILE)]):
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert res.returncode == 0, "Node 执行失败 (%s):\n%s\n%s" % (cmd, res.stdout, res.stderr)
