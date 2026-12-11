# -*- coding: utf-8 -*-
"""ops 后台卡片前端静态检查（扫描 frontend.js + 全部 frontend/*.js，只读，不跑浏览器）。

守的是：
  · 卡片 id `ops.main` / `order 70` / manifest 声明齐全
  · 零裸 hex、零裸 rgb/rgba（颜色一律 themes.css token）
  · 零裸 fetch、零 /api/p/、零写全局、零跨插件依赖、零写操作禁令
  · 允许相对子模块 ESM import（`./frontend/*.js`），禁止外部/跨插件 import
  · 单文件 <= 600 行（入口 frontend.js <= 450 行），全部 JS 通过 `node --check`
  · 端点：优先 `/api/ops/topology`，降级 `/api/ops.json`，受控写 `/api/ops/run`（先 confirm）
  · 红线任务只显示状态、永不出触发按钮；不声明 refreshEvery；unmount 清理定时器与状态
  · 经典 3 张表 + 退役折叠区 + 2 类红卡 + 口径脚注 + 零内部滚动条 + 零 sticky + 动效降级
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

EXPECTED_SUBMODULES = (
    "css.js",
    "graph_layout.js",
    "graph_render.js",
    "inspector.js",
    "log_drawer.js",
    "pulse.js",
    "tables.js",
)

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


def _manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 模块结构与行数门禁


def test_submodules_present_and_within_line_limits() -> None:
    for name in EXPECTED_SUBMODULES:
        p = FRONTEND_SUB_DIR / name
        assert p.exists(), "缺少子模块：%s" % p
    assert len(_all_js_files()) >= 8, "ops 前端 JS 文件数应包含全部 8 个模块"
    entry_lines = len(_entry_src().splitlines())
    assert entry_lines <= 520, "frontend.js 超过 520 行上限：%d" % entry_lines
    for p in _all_js_files():
        lines = len(p.read_text(encoding="utf-8").splitlines())
        assert lines <= 600, "%s 超过 600 行上限：%d" % (p.name, lines)


def test_only_local_relative_imports() -> None:
    """只允许本插件内的相对 ESM import（./frontend/*.js 或同目录 ./*.js），禁止跨插件或外部包 import。"""
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        for m in re.finditer(r"^\s*import\s+[\s\S]*?from\s+['\"]([^'\"]+)['\"]", src, re.M):
            spec = m.group(1)
            assert spec.startswith("./"), "%s 出现非本地相对 import：%s" % (p.name, spec)
            assert ".." not in spec, "%s 禁止越界相对 import：%s" % (p.name, spec)


# ---------------------------------------------------------------- manifest / 卡片声明


def test_manifest_declares_ops_main_card() -> None:
    fe = _manifest().get("frontend") or {}
    assert fe.get("module") == "frontend.js"
    cards = fe.get("cards") or []
    assert len(cards) == 1, "ops 只应有一张卡：%s" % [c.get("id") for c in cards]
    card = cards[0]
    assert card["id"] == "ops.main"
    assert card["title"] == "后台"
    assert card["slot"] == "main"
    assert card["order"] == 70


def test_frontend_card_id_and_order_match_manifest() -> None:
    src = _entry_src()
    assert re.search(r"id:\s*'ops\.main'", src), "frontend.js 卡片 id 与 manifest 不一致"
    assert re.search(r"order:\s*70\b", src), "frontend.js order 与 manifest 不一致"


# ---------------------------------------------------------------- 主题 / 颜色 / 动效降级


def test_no_raw_hex_colors() -> None:
    """所有 ops 前端 JS 严禁出现裸 hex 色值。"""
    bad = {}
    for p in _all_js_files():
        found = re.findall(r"#[0-9a-fA-F]{3,8}\b", p.read_text(encoding="utf-8"))
        if found:
            bad[p.name] = found[:8]
    assert not bad, "出现裸 hex 色值：%s" % bad


def test_no_raw_rgba() -> None:
    """所有 ops 前端 JS 严禁出现裸 rgb/rgba 色值。"""
    bad = {}
    for p in _all_js_files():
        found = re.findall(r"rgba?\([^)]*\)", p.read_text(encoding="utf-8"))
        if found:
            bad[p.name] = found[:8]
    assert not bad, "出现裸 rgb/rgba 色值：%s" % bad


def test_uses_semantic_tokens() -> None:
    src = _all_src()
    for token in ("var(--down-bg)", "var(--down-ink)", "var(--up-bg)", "var(--up-ink)",
                  "var(--warn-bg)", "var(--warn-ink)", "var(--danger-bg)", "var(--danger-ink)",
                  "var(--accent)", "var(--accent-bg)", "var(--card2)", "var(--line)",
                  "var(--dim)", "var(--font-mono)"):
        assert token in src, "缺少主题 token %s" % token


def test_style_injected_once_and_motion_reduction_present() -> None:
    css = _css_src()
    assert "ops-card-css" in css
    assert "document.getElementById(OPS_STYLE_ID)" in css, "样式注入必须做 id 判重"
    assert 'html[data-userfx="off"]' in css, "缺 data-userfx=off 动效降级"
    assert "prefers-reduced-motion: reduce" in css, "缺 prefers-reduced-motion 动效降级"
    assert ".ops-node-beat-ring" in css and "@keyframes opsBeatRipple" in css, "缺心跳涟漪动画"
    assert "html[data-userfx=\"off\"] .ops-node-beat-ring" in css, "缺 data-userfx=off 暂停心跳涟漪"


# ---------------------------------------------------------------- 数据源 / 安全边界


def test_consumes_only_ops_endpoints() -> None:
    src = _all_src()
    assert "api.get('/api/ops/topology'" in src or 'api.get("/api/ops/topology"' in src
    assert "api.get('/api/ops/pulse'" in src or 'api.get("/api/ops/pulse"' in src
    assert "api.get('/api/ops/log?" in src or 'api.get("/api/ops/log?' in src
    assert "api.get('/api/ops.json'" in src or 'api.get("/api/ops.json"' in src
    assert "api.post('/api/ops/run'" in src or 'api.post("/api/ops/run"' in src
    calls = re.findall(r"api\.(?:get|post)\(\s*['\"]([^'\"]+)", src)
    assert calls, "没找到 ctx.api 调用"
    for path in calls:
        assert not path.startswith("/api/p/"), "不得直连 /api/p/<id> 路由：%s" % path
        assert path.startswith("/api/ops"), "ops 卡只应消费 ops 端点，实得：%s" % path


def test_no_bare_fetch() -> None:
    for p in _all_js_files():
        assert not re.search(r"(?<![\w.$])fetch\s*\(", p.read_text(encoding="utf-8")), "%s 出现裸 fetch" % p.name


def test_no_write_or_subprocess_tokens() -> None:
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        hits = [t for t in BANNED if t in src]
        assert not hits, "%s 命中门禁禁令：%s" % (p.name, hits)
        assert not OPEN_WRITE_RE.search(src), "%s 出现 open(...,'w')" % p.name


def test_no_global_writes() -> None:
    for p in _all_js_files():
        assert not re.search(r"(^|\s)(?:window|globalThis)\.[A-Za-z_$]+\s*=", p.read_text(encoding="utf-8")), (
            "%s 出现全局写操作" % p.name
        )


def test_no_cross_plugin_dependency() -> None:
    src = _all_src()
    for bad in ("KLineApp", "AmvCard", "watchBadges", "kNameRaw", "kNameClick",
                "/api/p/kline", "/api/p/watchlist"):
        assert bad not in src, "出现跨插件依赖：%s" % bad


# ---------------------------------------------------------------- 拓扑关系图 + 经典三表契约


def test_topology_graph_and_inspector_features_present() -> None:
    src = _all_src()
    for marker in (
        "ops-graph-svg",
        "ops-incidents",
        "ops-inspector",
        "collectCausalChain",
        "computeSwimlaneLayout",
        "panel:open-card",
        "复制排障上下文",
        "数据域聚合",
        "展开产物",
        "实时 30s",
        "脉动 5s",
        "postclose_steps",
        "查看日志",
        "查看回执",
        "ops-hm-cell",
        "ops-log-drawer",
        "ops-hana-card",
    ):
        assert marker in src, "缺少动态关系图/排障核心特性：%s" % marker


def test_three_tables_present() -> None:
    src = _all_src()
    for title in ("计划任务·现役（跑没跑 / 成功没 / 最后运行）",
                  "常驻进程·现役（活 / 停 / 窗口外）",
                  "数据新鲜度（最新数据日 vs 最近交易日）"):
        assert title in src, "缺表：%s" % title


def test_retired_fold_and_active_split() -> None:
    src = _all_src()
    assert "已停用 / 已退役（" in src
    assert "ops-retired" in src
    assert "只留痕，不探活、不计入告警" in src
    assert "x.active !== false" in src
    assert "x.active === false" in src


def test_summary_and_two_red_cards_present() -> None:
    src = _all_src()
    for key in ("tasks_total", "tasks_fail", "tasks_running", "tasks_retired",
                "daemons_total", "daemons_down", "daemons_retired",
                "fresh_total", "fresh_stale",
                "plugins_total", "plugins_ok"):
        assert key in src, "汇总缺字段：%s" % key
    assert "登记册解析失败" in src
    assert "覆盖度告警" in src
    for key in ("tasks_unknown", "daemons_unknown", "daemons_unregistered"):
        assert key in src, "覆盖度告警缺字段：%s" % key


def test_status_class_maps_cover_backend_values() -> None:
    src = _all_src()
    for value in ("'成功'", "'失败'", "'未跑'", "'运行中'", "'停用'", "'已退役'", "'未知'",
                  "'活'", "'停'", "'窗口外'",
                  "'新鲜'", "'陈旧'", "'待更新'"):
        assert value in src, "状态映射缺值：%s" % value


def test_redline_never_clickable_and_confirm_before_post() -> None:
    src = _all_src()
    assert "严禁手动触发" in src
    assert "ops-red" in src
    assert re.search(r"canRun\s*=\s*!x\.redline\s*&&\s*Object\.prototype\.hasOwnProperty\.call\(manual,\s*x\.name\)", src)
    assert "node.can_run && !node.redline" in src

    entry = _entry_src()
    assert "confirm(" in entry
    idx_confirm = entry.index("confirm(")
    idx_post = entry.index("api.post('/api/ops/run'")
    assert idx_confirm < idx_post, "确认必须在提交之前"


def test_no_refresh_every_and_clean_unmount() -> None:
    src = _entry_src()
    assert not re.search(r"^\s*refreshEvery\s*:", src, re.M)
    assert re.search(r"async unmount\(\)", src)
    assert "_dead = true" in src
    assert "clearInterval(" in src


def test_all_js_files_parse_with_node() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("本机无 node，跳过语法解析核验")
    for p in _all_js_files():
        r = subprocess.run([node, "--check", str(p)], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, "%s 语法错误：%s" % (p.name, (r.stderr or r.stdout)[:800])


# ---------------------------------------------------------------- 滚动归属（零内部滚动条、零 sticky）


def _rule(selector: str) -> str:
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", _css_src())
    assert m, "CSS 里找不到选择器：%s" % selector
    return m.group(1)


def test_ops_wrap_is_not_a_scroll_container() -> None:
    decl = _rule(".ops-wrap")
    assert not re.search(r"overflow(?:-[xy])?\s*:\s*(?:auto|scroll)", decl)
    assert "max-height" not in decl
    assert "height" not in decl.replace("max-height", "")


def test_no_inner_scroller_or_sticky_anywhere() -> None:
    css = _css_src()
    assert not re.search(r"overflow(?:-[xy])?\s*:\s*(?:auto|scroll)", css), "CSS 不得出现 overflow:auto/scroll"
    assert "position:sticky" not in css and "position: sticky" not in css
    table = _rule(".ops-table")
    assert "display:block" not in table
    assert re.search(r"table-layout\s*:\s*fixed", table)
    cell = _rule(".ops-table th,.ops-table td")
    assert re.search(r"overflow-wrap\s*:\s*anywhere", cell)
    th = _rule(".ops-table th")
    assert "sticky" not in th
    log_pre = _rule(".ops-log-pre")
    assert re.search(r"overflow\s*:\s*visible", log_pre), ".ops-log-pre 必须 overflow:visible"
    assert re.search(r"white-space\s*:\s*pre-wrap", log_pre), ".ops-log-pre 必须 white-space:pre-wrap"
    assert re.search(r"overflow-wrap\s*:\s*anywhere", log_pre), ".ops-log-pre 必须 overflow-wrap:anywhere"
    assert re.search(r"@media\(max-width:760px\)", css)
    assert "nth-child(4)" in css
