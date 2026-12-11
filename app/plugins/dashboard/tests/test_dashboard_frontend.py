# -*- coding: utf-8 -*-
"""dashboard 卡片前端静态与模块化契约检查（扫描 frontend.js + frontend/{css,hero,tables}.js + Node 单测）。

守的是 docs/PANEL_V2_REDESIGN_MASTER_PLAN.md §③ 与 tools/cutover_gate.py 的静态禁令：
  · 模块拆分：frontend.js + frontend/{css,hero,tables}.js，每文件严格 <= 400 行，import 期零 DOM 副作用
  · 零裸色：禁用 #hex / rgb() / rgba()（颜色 100% 走 themes.css 语义 token）
  · 零跨插件 import、零写全局、零裸 fetch、零写盘/子进程禁令
  · 只吃 ctx.api.get / ctx.api.post；只读 /api/ledger?mode=paper、/api/p/dashboard/dashboard、/api/p/dashboard/gates
  · 刷新纪律：refreshEvery 3000 + setHtml 内容比对后再写（防闪）+ 并发在途跳过
  · 视觉契约：三闸门 Hero 条（含仓位上限进度尺 + 呼吸点）、6 KPI Bento 卡片、分页工作台、持仓股池透传 K 线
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
NODE_TEST_FILE = PLUGIN_DIR / "tests" / "js" / "dashboard_frontend.test.mjs"

EXPECTED_SUBMODULES = ("css.js", "hero.js", "tables.js")

# 与 tools/cutover_gate.py::_check_no_write_code 同一份禁令（此处只守本插件前端）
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


# ---------------------------------------------------------------- 模块拆分 / 行数 / import 纪律


def test_submodules_present_and_within_400_lines() -> None:
    for name in EXPECTED_SUBMODULES:
        p = FRONTEND_SUB_DIR / name
        assert p.exists(), "缺少子模块：%s" % p
    for p in _all_js_files():
        lines = len(p.read_text(encoding="utf-8").splitlines())
        assert lines <= 400, "%s 超过 400 行上限：%d" % (p.name, lines)


def test_only_local_relative_imports() -> None:
    """只允许本插件内相对 ESM import（./...），禁止跨插件或外部包 import。"""
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        for m in re.finditer(r"^\s*import\s+[\s\S]*?from\s+['\"]([^'\"]+)['\"]", src, re.M):
            spec = m.group(1)
            assert spec.startswith("./"), "%s 出现非本地相对 import：%s" % (p.name, spec)
            assert ".." not in spec, "%s 禁止越界相对 import：%s" % (p.name, spec)


def test_no_top_level_dom_side_effects() -> None:
    """import 期必须零 DOM 依赖与副作用（css 注入必须在 mount 内通过 ensureDashboardCss 执行）。"""
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        # 第 0 列顶层不得出现 if (...document...) 或 document.xxx 调用
        assert not re.search(r"^(?:if\s*\([^)]*\bdocument\b|document\.)", src, re.M), (
            "%s 存在顶层 DOM 副作用语句" % p.name
        )
    assert "ensureDashboardCss();" in _entry_src()


# ---------------------------------------------------------------- 主题 / 颜色


def test_no_raw_hex_or_rgb_colors() -> None:
    """零裸色红线：禁止裸 #hex 与 rgb()/rgba()。"""
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        hex_found = re.findall(r"#[0-9a-fA-F]{3,8}\b", src)
        assert not hex_found, "%s 出现裸 hex 色值：%s" % (p.name, hex_found[:8])
        rgb_found = re.findall(r"rgba?\([^)]*\)", src, re.I)
        assert not rgb_found, "%s 出现裸 rgb/rgba 色值：%s" % (p.name, rgb_found[:8])


def test_uses_theme_tokens_and_shell_fx_classes() -> None:
    src = _all_src()
    for token in (
        "var(--up)", "var(--down)", "var(--warn)", "var(--danger)",
        "var(--dim)", "var(--accent)", "var(--card)", "var(--card2)",
        "tabular-nums", 'html[data-userfx="off"]', "prefers-reduced-motion",
        "gate-lamp card", "kpi dash-card",
    ):
        assert token in src, "缺少主题 token 或壳动效类：%s" % token


def test_up_is_red_down_is_green() -> None:
    """红涨绿跌（--up 走红、--down 走绿，涨用 up 类）。"""
    src = _all_src()
    assert re.search(r"\.db-root \.up\{color:var\(--up\)\}", src)
    assert re.search(r"\.db-root \.down\{color:var\(--down\)\}", src)
    assert "return n > 0 ? 'up' : 'down';" in src


# ---------------------------------------------------------------- 写盘 / 全局 / 端点


def test_no_write_or_subprocess_tokens() -> None:
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        hits = [t for t in BANNED if t in src]
        assert not hits, "%s 命中门禁禁令：%s" % (p.name, hits)
        assert not OPEN_WRITE_RE.search(src), "%s 出现 open(...,'w') 写模式" % p.name


def test_no_global_writes() -> None:
    """卡片只操作自己的 root，不写全局变量。"""
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        assert not re.search(r"(^|\s)(?:window|globalThis)\.[A-Za-z_$]+\s*=", src), (
            "%s 存在写全局变量行为" % p.name
        )


def test_only_ctx_api_no_bare_fetch() -> None:
    for p in _all_js_files():
        assert "fetch(" not in p.read_text(encoding="utf-8"), "%s 应统一走 ctx.api，不直接 fetch" % p.name
    assert "api.get(" in _entry_src()


def test_consumes_root_endpoints() -> None:
    """数据端点全部保持只读契约路径。"""
    src = _entry_src()
    for path in ("/api/ledger?mode=paper", "/api/p/dashboard/dashboard", "/api/p/dashboard/gates"):
        assert "'" + path in src or '"' + path in src, "缺少端点 %s" % path
    assert "/api/status" not in _all_src(), "已净空 V1 引擎状态接口依赖"
    calls = re.findall(r"""api\.get\(\s*['"]([^'"]+)['"]""", src)
    assert len(calls) == 3, "应只拉取 3 个端点：%s" % calls
    for path in calls:
        assert path.startswith("/api/"), "读端点必须用绝对 /api/ 路径：%s" % path


# ---------------------------------------------------------------- 刷新纪律（防闪）


def test_refresh_every_is_3000() -> None:
    src = _entry_src()
    assert re.search(r"const REFRESH_MS = 3000;", src), "refreshEvery 必须为 3000"
    assert re.search(r"refreshEvery:\s*REFRESH_MS", src)


def test_sethtml_cache_compare() -> None:
    """内容比对后才写 DOM，避免 3s 重建闪烁。"""
    src = _entry_src()
    m = re.search(r"const setHtml = \(el, html, key\) => \{(.+?)\n      \};", src, re.S)
    assert m, "找不到 setHtml 实现"
    body = m.group(1)
    assert "S.html[key] === html" in body
    assert "return false;" in body
    assert "el.innerHTML = html;" in body


def test_shell_built_once() -> None:
    """骨架只在 mount 里建一次；refresh 只走 load → render。"""
    src = _entry_src()
    mount_start = src.index("async mount(root, ctx)")
    refresh_start = src.index("async refresh()")
    mount_body = src[mount_start:refresh_start]
    refresh_body = src[refresh_start:]
    assert "root.append(wrap)" in mount_body
    assert "innerHTML" not in refresh_body
    assert "S.load()" in refresh_body


def test_refresh_skips_inflight() -> None:
    src = _entry_src()
    assert "if (S.loading) return;" in src


# ---------------------------------------------------------------- 视觉结构与业务契约


def test_hero_three_gates_ruler_and_pulse() -> None:
    src = _all_src()
    assert "gate-lamp" in src
    for cls in ("g-GREEN", "g-YELLOW", "g-RED", "g-UNKNOWN"):
        assert cls in src
    for gate in ("gate1", "gate2", "gate3"):
        assert gate in src
    for marker in ("市场状态", "仓位上限", "风控闸门", "db-cap-ruler", "db-pulse", "computePositionMetrics"):
        assert marker in src, "Hero 条缺少关键实现：%s" % marker


def test_kpi_six_bento_cells() -> None:
    src = _all_src()
    for label in ("总资产", "当日盈亏", "累计收益", "可用资金", "持仓市值", "仓位占比"):
        assert label in src, "KPI Bento 网格缺格：%s" % label
    assert "is-up" in src and "is-down" in src


def test_workbench_tabs_streamlined_positions_and_kline_pool() -> None:
    src = _all_src()
    for tab in ("持仓", "活跃委托", "历史成交"):
        assert tab in src
    assert "const POS_HEADS = ['标的', '持仓 / 可用', '成本 / 现价', '累计盈亏', '当日盈亏', '市值 / 仓位', '止损 / 防线'];" in src
    for marker in ("cost_fallback", "src-tag", "db-mbar", "db-def-pill", "buildPositionPool", "_klineList", "panel:open-kline"):
        assert marker in src, "工作台缺少核心特性：%s" % marker
    assert 'data-open-kline="' in src


def test_empty_states() -> None:
    src = _all_src()
    for msg in ("无持仓", "今日无成交", "无活跃单", "今日无流水"):
        assert msg in src


def test_paper_only_no_v1_live_switch() -> None:
    src = _all_src()
    assert "模拟盘账本" in src
    for v1_token in ("switchMode", "panel_ledger_mode", "执行器 ", "已急停", "已签收可下单"):
        assert v1_token not in src, "仍残留 V1 文案/逻辑：%s" % v1_token


def test_cancel_button_calls_paper_api() -> None:
    src = _all_src()
    assert 'data-cancel="' in src and 'data-ccancel="' in src
    assert "/api/order/cancel" in src and "/api/condition/cancel" in src
    assert "order_id" in src and "cond_id" in src
    assert "api.post(" in src


def test_watchdog_badge_retained() -> None:
    src = _all_src()
    assert "看门狗 " in src
    assert "模拟盘账本" in src


def test_manifest_card_matches_frontend() -> None:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    cards = data["frontend"]["cards"]
    ids = [c["id"] for c in cards]
    assert ids == ["dashboard.main"]
    assert len(ids) == len(set(ids))
    src = _entry_src()
    assert "export default" in src
    assert re.search(r"id: 'dashboard\.main'", src)
    assert "mount(" in src and "unmount(" in src and "refresh(" in src


# ---------------------------------------------------------------- Node 语法与行为单测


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
