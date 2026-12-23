# -*- coding: utf-8 -*-
"""K线 v2 工作台全量静态与 Node 运行时契约守卫（2026-12-10；2026-12-11 旧版引擎彻底退役）。

守卫范围：`app/plugins/kline/frontend/v2/*.js` + `app/plugins/kline/frontend.js` 接线：
  1. 单文件行数 <= 600L，全量核心模块齐全；
  2. 零裸 #hex、零裸 rgb()/rgba()；
  3. 全部内部相对 import 携带 ?v=<manifest.version>；
  4. 全部 var(--token) 均定义于 app/web/themes.css（或本文件内局部声明）；
  5. 零 cutover_gate.py 禁写子串；
  6. v2/index.js 绝不加载 hqchart 或 jquery，仅加载 LC v5 与画线扩展两份 vendor（并校验画线库本地 vpBars 补丁及旧版资产已物理清理）；
  7. 确认偏好与核心交互不漂移（左列表默认收起、右抽屉状态持久化、Space 瞬切、分时成交对比默认开、并列模式接入、唯一引擎 v2）。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
ROOT = PLUGIN.parents[2]
V2_DIR = PLUGIN / "frontend" / "v2"
ENTRY = PLUGIN / "frontend.js"
THEMES_CSS = ROOT / "app" / "web" / "themes.css"
SHELL_CSS = ROOT / "app" / "web" / "shell.css"

EXPECTED_V2_FILES = {
    "chanlun_calc.js",
    "chart_candle.js",
    "chart_intraday.js",
    "compare_view.js",
    "ctx_menu.js",
    "data_cache.js",
    "drawer_f10.js",
    "drawer_order.js",
    "drawer_quote.js",
    "drawer_score.js",
    "drawings.js",
    "host.js",
    "host_chrome.js",
    "ind_panel.js",
    "index.js",
    "indicators_calc.js",
    "overlay_drag.js",
    "overlay_lines.js",
    "overlays.js",
    "primitives.js",
    "split_info.js",
    "store.js",
    "struct_calc.js",
    "struct_render.js",
    "styles.js",
    "styles_craft.js",
    "sub_legend.js",
    "theme.js",
    "tianyan_calc.js",
    "tianyan_floor.js",
}

CUTOVER_BANNED = (
    ".write_text(", ".write_bytes(", ".mkdir(", ".touch(", ".unlink(",
    ".rmdir(", ".symlink_to(",
    "os.remove(", "os.unlink(", "os.rename(", "os.replace(",
    "os.makedirs(", "shutil.rmtree(", "shutil.move(", "shutil.copy",
    "json.dump(", ".to_sql(", ".to_csv(", ".to_parquet(",
    "INSERT INTO", "INSERT OR", "UPDATE ", "DELETE FROM", "DROP TABLE", "CREATE TABLE",
    "requests.post", "requests.put", "requests.delete", "requests.patch",
    "urllib.request.urlopen", "httpx.post", "httpx.put",
    "subprocess.", "os.system(", "os.popen(", "Popen(",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def _manifest_version() -> str:
    return str(json.loads(_read(PLUGIN / "plugin.json"))["version"])


def _v2_files() -> list[Path]:
    return sorted(V2_DIR.glob("*.js"))


def _node_bin() -> str | None:
    exe = shutil.which("node")
    if exe:
        return exe
    for cand in (r"C:\Program Files\nodejs\node.exe", "/usr/local/bin/node", "/usr/bin/node"):
        if Path(cand).exists():
            return cand
    return None


def test_v2_module_inventory_and_line_budget() -> None:
    files = _v2_files()
    names = {f.name for f in files}
    missing = sorted(EXPECTED_V2_FILES - names)
    assert not missing, f"frontend/v2 缺少模块: {missing}"
    over = {f.name: len(_read(f).splitlines()) for f in files if len(_read(f).splitlines()) > 600}
    assert not over, f"以下 v2 模块超过 600 行红线: {over}"


def test_v2_zero_raw_hex_and_rgba() -> None:
    bad_hex: dict[str, list[str]] = {}
    bad_rgb: dict[str, list[str]] = {}
    for f in _v2_files():
        src = _read(f)
        h = re.findall(r"#[0-9a-fA-F]{3,8}\b", src)
        if h:
            bad_hex[f.name] = h[:6]
        r = re.findall(r"rgba?\([^)]*\)", src)
        if r:
            bad_rgb[f.name] = r[:6]
    assert not bad_hex, f"v2 模块出现裸 hex 色值: {bad_hex}"
    assert not bad_rgb, f"v2 模块出现裸 rgb/rgba 色值: {bad_rgb}"


def test_v2_every_relative_import_carries_manifest_version() -> None:
    ver = _manifest_version()
    edge_re = re.compile(r"""from\s+['"](\.{1,2}/[^'"]+\.js)(\?v=([^'"]*))?['"]""")
    bad: list[str] = []
    edges = 0
    for f in _v2_files() + [ENTRY]:
        src = _read(f)
        for m in edge_re.finditer(src):
            edges += 1
            spec, q, v = m.group(1), m.group(2), m.group(3)
            if not q:
                bad.append(f"{f.name}: import {spec} 缺 ?v=")
            elif v != ver:
                bad.append(f"{f.name}: import {spec} 版本 {v} != manifest {ver}")
    assert edges >= 30, f"v2 内部 import 边数异常偏少: {edges}"
    assert not bad, f"v2 相对 import 版本不一致: {bad}"


def test_v2_every_css_token_exists_in_themes_css() -> None:
    tokens = set(re.findall(r"(--[a-z0-9-]+)\s*:", _read(THEMES_CSS)))
    if SHELL_CSS.is_file():
        tokens |= set(re.findall(r"(--[a-z0-9-]+)\s*:", _read(SHELL_CSS)))
    bad: dict[str, list[str]] = {}
    for f in _v2_files():
        src = _read(f)
        used = set(t for t, fb in re.findall(r"var\(\s*(--[a-z0-9-]+)(\s*,)?", src) if not fb)
        declared = set(re.findall(r"(--[a-z0-9-]+)\s*:", src))
        missing = sorted(t for t in used if t not in tokens and t not in declared)
        if missing:
            bad[f.name] = missing
    assert not bad, f"v2 模块引用了 themes.css/shell.css 未定义 token: {bad}"


def test_v2_zero_cutover_banned_write_substrings() -> None:
    hits: dict[str, list[str]] = {}
    for f in _v2_files():
        src = _read(f)
        found = [sub for sub in CUTOVER_BANNED if sub in src]
        if found:
            hits[f.name] = found
    assert not hits, f"v2 模块命中 cutover_gate 禁写子串: {hits}"


def test_v2_index_never_loads_hqchart_or_jquery() -> None:
    ver = _manifest_version()
    src = _read(V2_DIR / "index.js")
    low = src.lower()
    assert "hqchart" not in low, "v2/index.js 不得加载或引用 hqchart"
    assert "jquery" not in low, "v2/index.js 不得加载或引用 jquery"
    assert "lightweight-charts.standalone.production.js" in src, "v2/index.js 缺 LC v5 脚本"
    assert "lightweight-charts-drawing.umd.js" in src, "v2/index.js 缺画线扩展脚本"
    assert f"const VER = '{ver}';" in src, f"v2/index.js 版本常量与 manifest {ver} 不一致"
    # 旧版资产应已彻底物理清理
    fe = PLUGIN / "frontend"
    for dead in (
        fe / "legacy",
        fe / "legacy_modal.js",
        fe / "legacy_panels.js",
        fe / "labels_layer.js",
        fe / "score_strip.js",
        fe / "vendor" / "hqchart.umychart.min.js",
        fe / "vendor" / "jquery.min.js",
    ):
        assert not dead.exists(), f"已退役旧版资产仍残留在磁盘: {dead}"
    # 守住画线扩展本地补丁（原 test_kline_legacy_mount.py 迁入）
    vendor = _read(fe / "vendor" / "lightweight-charts-drawing.umd.js")
    assert "this.coords.vpBars=" in vendor, "绘图库未挂 volumeProfileBars 覆盖口"
    assert "n.vpBars?n.vpBars():n.bars()" in vendor, "区间筹码算量未走覆盖口"


def test_v2_frontend_entry_wires_v2_and_retires_legacy() -> None:
    ver = _manifest_version()
    src = _read(ENTRY)
    assert f'./frontend/v2/index.js?v={ver}' in src, "frontend.js 未引入 v2/index.js"
    assert "legacy_modal" not in src, "frontend.js 应已移除 legacy_modal.js 回滚通道"
    assert "openKlineV2" in src and "closeKlineV2" in src
    assert "openKlineStandalone = openKline" in src
    assert f"export {{ openCompare, closeCompare, openCompareStandalone }} from './frontend/compare.js?v={ver}';" in src
    ind_src = _read(V2_DIR / "ind_panel.js")
    assert "渲染引擎" not in ind_src and "切回旧版" not in ind_src, "图层面板应已移除旧版渲染引擎切换开关"
    idx_src = _read(V2_DIR / "index.js")
    assert "'v2.kline.engine'" in idx_src and "'kline_engine'" in idx_src, "v2/index.js 应清理遗留引擎键"


def test_v2_preferences_and_core_ux_contracts() -> None:
    store_src = _read(V2_DIR / "store.js")
    host_src = _read(V2_DIR / "host.js")
    chrome_src = _read(V2_DIR / "host_chrome.js")

    # 1. 左列表默认收起，右抽屉持久化记忆
    assert "leftListOpen: lsGet(storage, LS_KEYS.listOpen) === '1'" in store_src
    assert "rightDrawerOpen: lsGet(storage, LS_KEYS.rightOpen) === '1'" in store_src
    # 2. 分时成交量对比默认开启
    assert "volDiffOn: lsGet(storage, LS_KEYS.volDiff) !== '0'" in store_src
    assert "volDiffBase: lsGet(storage, LS_KEYS.volDiffBase) === 'ma5' ? 'ma5' : 'prev'" in store_src
    # 3. Space 瞬切（单图 K↔分时、并列全网切、分屏切焦点）
    assert "toggleIntradayCandle" in store_src and "toggleIntradayCandle()" in host_src
    assert "if (k === ' ')" in host_src and "compareView.toggleIntraday()" in host_src
    # 4. 多股并列模式接入工作台 + 7层 Esc + overlay 栈同步
    assert "createCompareView(" in host_src
    assert "__v2Overlay?.push?.('kline')" in host_src and "__v2Overlay?.pop?.('kline')" in host_src
    assert "stopImmediatePropagation()" in host_src
    # 5. 内联 volDiff 交互胶囊 + 历史分时回今日 + 键盘精灵搜股 + 内部 Toast
    assert "klv2-voldiff-pill" in chrome_src
    assert "klv2-hist-pill" in chrome_src
    assert "klv2-search" in chrome_src and "klv2-toast" in chrome_src


def test_v2_mf_retired_ctxmenu_dedup_and_kbd_scheme_a() -> None:
    store_src = _read(V2_DIR / "store.js")
    ind_src = _read(V2_DIR / "ind_panel.js")
    host_src = _read(V2_DIR / "host.js")
    chrome_src = _read(V2_DIR / "host_chrome.js")
    ov_src = _read(V2_DIR / "overlays.js")

    # 1. 主力动向(mf) 副图已下架，配置与请求归零
    assert "SUB_KEYS = Object.freeze(['amount', 'amv', 'kdj', 'brick', 'macd', 'rsi', 'tianyan'])" in store_src
    assert "mf: false" in store_src and "slot.sub.mf = false" in store_src
    assert "主力动向" not in ind_src
    assert "lastCandleHasMf" not in host_src and "onMf:" not in host_src and "mfLookback" not in host_src

    # 2. 悬停级联右键菜单去重与 4 分组高频交易动线：保留自选/标签/辅助线开关，不含旧版低频下钻项
    ctx_src = _read(V2_DIR / "ctx_menu.js")
    assert "createCtxMenu" in ov_src
    assert "id: 'watch'" in ctx_src and "id: 'label'" in ctx_src and "id: 'aux'" in ctx_src
    assert "委托挂单线" in ctx_src and "极简纯 K 线模式" in ctx_src
    for removed in ("sub:main", "sub:intra", "'compare'", "'refresh'", "klv2-ctx-back"):
        assert removed not in ov_src and removed not in ctx_src, f"右键菜单不应再包含 {removed}"

    # 3. 快捷键方案 A + Ctrl+M 换回 G
    assert "Ctrl+M" not in host_src and "Ctrl+M" not in chrome_src
    assert "纯键盘精灵模式（字母直搜，功能键改用 Alt+字母）" in ind_src
    assert "createKlineKeyHandler" in host_src and "'kbdWizard'" in host_src
    assert "v2.kline.kbdWizard" in chrome_src


def test_v2_bull_bear_and_tug_retired() -> None:
    banned = (
        "多空博弈",
        "拔河",
        "calcBullBearMetrics",
        "createTugWidget",
        "createBgBandsPrimitive",
        "klv2-tug-widget",
        "klv2-climax-tip",
        "resetTugPos",
    )
    hits: dict[str, list[str]] = {}
    for f in _v2_files():
        src = _read(f)
        found = [tok for tok in banned if tok in src]
        if found:
            hits[f.name] = found
    assert not hits, f"已退役的多空博弈/拔河残留未清零: {hits}"


def test_v2_host_and_index_node_runtime_smoke() -> None:
    node = _node_bin()
    if not node:
        pytest.skip("未找到 node，跳过 v2 宿主运行时冒烟")
    script = """
import assert from 'node:assert/strict';
import { createKlineStore } from './app/plugins/kline/frontend/v2/store.js?v=0.9.72';
import { sharedCache } from './app/plugins/kline/frontend/v2/data_cache.js?v=0.9.72';
import { createHostChrome, deriveBackLabel, fmtDate8, fmtHudAmt, fmtSignedAmt } from './app/plugins/kline/frontend/v2/host_chrome.js?v=0.9.72';
import { createKlineHost } from './app/plugins/kline/frontend/v2/host.js?v=0.9.72';
import { VENDOR_SCRIPTS, openKlineV2, closeKlineV2, mountEmbeddedV2, cleanupLegacyEngineStorage } from './app/plugins/kline/frontend/v2/index.js?v=0.9.72';

// 1. V2 is the sole engine; vendor scripts exclude hqchart/jquery; stale engine keys are cleaned up
assert.equal(VENDOR_SCRIPTS.length, 2);
assert.ok(VENDOR_SCRIPTS.every((s) => /lightweight-charts/.test(s.src)));
const stale = { 'v2.kline.engine': 'legacy', kline_engine: 'legacy', keep_me: '1' };
cleanupLegacyEngineStorage({
  getItem: (k) => (k in stale ? stale[k] : null),
  removeItem: (k) => { delete stale[k]; },
});
assert.equal('v2.kline.engine' in stale, false);
assert.equal('kline_engine' in stale, false);
assert.equal(stale.keep_me, '1');

// 2. Store preferences defaults
const mem = {};
const ls = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); } };
const st = createKlineStore({ storage: ls });
assert.equal(st.get().leftListOpen, false, 'leftListOpen must default false');
assert.equal(st.get().rightDrawerOpen, false, 'rightDrawerOpen defaults false until persisted');
assert.equal(st.get().rightDrawerTab, 'score', 'rightDrawerTab must default to score');
assert.equal(st.get().volDiffOn, true, 'volDiffOn must default true');
assert.equal(st.get().volDiffBase, 'prev', 'volDiffBase must default prev');
st.toggleRightDrawer('f10');
assert.equal(mem['v2.kline.rightOpen'], '1', 'rightDrawerOpen must persist');
assert.equal(mem['v2.kline.rightTab'], 'f10', 'rightDrawerTab must persist');
const st2 = createKlineStore({ storage: ls });
assert.equal(st2.get().rightDrawerOpen, true, 'rightDrawerOpen must restore from localStorage');
assert.equal(st2.get().rightDrawerTab, 'f10', 'rightDrawerTab must restore from localStorage');
st2.openStock({ code: '300750.SZ', name: '宁德时代', period: 'd' });
st2.toggleIntradayCandle();
assert.equal(st2.get().period, 't');
assert.equal(st2.get().rightDrawerOpen, true, 'period switch must never toggle rightDrawerOpen');
assert.equal(st2.get().rightDrawerTab, 'quote', 'intraday auto-switches tab to quote');
st2.toggleIntradayCandle();
assert.equal(st2.get().period, 'd');
assert.equal(st2.get().rightDrawerTab, 'f10', 'candle restores rightKlineTab');

// 3. Pure chrome helpers & Node-safe guards
assert.equal(deriveBackLabel(null, { __v2Overlay: { stack: ['sector', 'kline'] } }), '← 返回板块详情');
assert.equal(deriveBackLabel(null, { __v2Overlay: { stack: ['compare', 'kline'] } }), '← 返回多股并列');
assert.equal(deriveBackLabel({ getElementById: (id) => (id === 'main-title' ? { textContent: '自选池' } : null) }, {}), '← 返回自选池');
assert.equal(fmtDate8('20261209'), '2026-12-09');
assert.equal(fmtHudAmt(150000000), '1.50亿');
assert.equal(fmtSignedAmt(-25000000, 'amount'), '-2500.0万');
const noopChrome = createHostChrome(st, sharedCache, {});
assert.equal(noopChrome.isSearchOpen(), false);
const noopHost = createKlineHost(st, sharedCache);
assert.equal(typeof noopHost.open, 'function');
assert.equal(typeof openKlineV2, 'function');
assert.equal(typeof closeKlineV2, 'function');
assert.equal(typeof mountEmbeddedV2, 'function');
console.log('V2_HOST_RUNTIME_SMOKE_OK');
""".strip()
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
    )
    assert proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")
    assert "V2_HOST_RUNTIME_SMOKE_OK" in (proc.stdout or "")
