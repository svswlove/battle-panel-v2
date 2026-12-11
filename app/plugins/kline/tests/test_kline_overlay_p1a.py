# -*- coding: utf-8 -*-
"""K 线前端纯函数层、共享轴与资源版本一致性契约测试。

注：早期自绘简化弹窗（overlay.js + indicators/subcharts/order_panel/order_model/alert_panel）
已于第三阶段退役；本文件保留对仍在役的 marks.js / frontend.js / compare* / labels* /
legacy_modal.js 以及插件内部 ?v= 版本一致性的全部契约校验。
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
FRONTEND = PLUGIN / "frontend"
MARKS = FRONTEND / "marks.js"
JS_TEST = HERE / "js" / "p1a_marks.test.mjs"


def _src(p: Path) -> str:
    # utf-8-sig：仓库里有 BOM 文件，普通 utf-8 会把 BOM 读成 U+FEFF（编程规范 §4.8）
    return p.read_text(encoding="utf-8-sig")


def _node_bin():
    exe = shutil.which("node")
    if exe:
        return exe
    for cand in (r"C:\Program Files\nodejs\node.exe", "/usr/local/bin/node", "/usr/bin/node"):
        if Path(cand).exists():
            return cand
    return None


def test_marks_module_is_single_helper():
    """marks.js 必须在，且是纯函数（不碰 DOM/网络）。"""
    src = _src(MARKS)
    assert "document." not in src.replace("// ", ""), "marks.js 必须保持纯函数（不碰 DOM）"
    assert "fetch(" not in src and "api.get" not in src, "marks.js 不许发请求"
    assert "export {" in src


def test_disabled_items_always_carry_reason():
    """禁用项必须有可见原因 —— 这是「不出假控件」的判据。"""
    marks = _src(MARKS)
    model = marks[marks.index("function buildMenuModel"):]
    assert "disabled: true" in model
    assert model.count("reason:") >= 3, "每个禁用项都要写 reason"


def test_marks_persist_under_legacy_key():
    """标记开关沿用旧版 ko_marks，尺寸用弹窗专属 key（不覆盖其它设置）。"""
    src = _src(MARKS)
    assert "const MARKS_KEY = 'ko_marks';" in src
    assert "const SIZE_KEY = 'klm_size_v1';" in src
    assert "const HLINE_KEY = 'klm_hlines_v1';" in src
    assert "{ bs: true, cost: true, order: true, cond: true }" in src


def test_only_whitelisted_files_exist():
    """frontend/ 下只保留已授权文件；不留 .bak 或 node_modules。"""
    allowed = (
        "canvas.js",
        "compare.css.js",
        "compare.js",
        "compare_bind.js",
        "compare_model.js",
        "compare_render.js",
        "labels.js",
        "labels_layer.js",
        "legacy_modal.js",
        "legacy_panels.js",
        "marks.js",
        "score_strip.js",
    )
    extra = [p.name for p in FRONTEND.glob("*.js") if p.name not in allowed]
    assert extra == [], f"frontend 下多了未授权文件：{extra}"
    for p in PLUGIN.rglob("*.bak"):
        raise AssertionError(f"禁留 .bak：{p}")
    for p in PLUGIN.rglob("node_modules"):
        raise AssertionError(f"禁留 node_modules：{p}")


def test_marks_pure_functions_in_node():
    node = _node_bin()
    if not node:
        pytest.skip("未找到 node，跳过纯函数单测")
    r = subprocess.run(
        [node, str(JS_TEST)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    assert "全过" in (r.stdout or ""), r.stdout
    assert "无数据不产线" in (r.stdout or "")


def test_menu_model_matches_old_marks_semantics():
    """旧版 markMenuHtml 的四项 + 全部关闭，一项不少。"""
    model = json.dumps(_src(MARKS), ensure_ascii=False)
    for label in ("买卖点", "持仓成本线", "委托线", "条件单线", "全部关闭"):
        assert label in model, f"菜单缺项：{label}"


def test_drawdaily_shares_single_axis():
    """drawDaily 必须用 marks.js 的共享轴，不许自备一份范围。"""
    src = _src(FRONTEND / "canvas.js")
    assert re.search(r"from '\./marks\.js(\?v=[^']+)?'", src), "canvas.js 未引用共享轴"
    i = src.index("export function drawDaily")
    j = src.index("// ---------------------------------------------------------------- 分时")
    body = src[i:j]
    assert "dailyAxis(bars, w, h" in body, "drawDaily 未调 dailyAxis"
    assert "closeVals" not in body, "drawDaily 还留着旧的 close 范围计算"
    assert "['close', 'yellow', 'white']" not in body, "drawDaily 还留着手写的取值表"


def test_axis_covers_ohlc_not_just_close():
    """价格范围必须覆盖 开/高/低，否则 high/low 会画出图外。"""
    src = _src(MARKS)
    i = src.index("function dailyAxis")
    body = src[i:i + 900]
    for k in ("'open'", "'high'", "'low'", "'close'"):
        assert k in body, f"dailyAxis 的取值表缺 {k}"
    assert "yellow" in body and "white" in body, "黄白线也要参与定范围"


def test_frontend_file_set_is_fixed():
    """前端文件面固定：第三阶段已退役 overlay.js 及其 5 个专属子模块，并完成大文件拆分。"""
    helpers = sorted(p.name for p in FRONTEND.glob("*.js"))
    assert helpers == [
        "canvas.js",
        "compare.css.js",
        "compare.js",
        "compare_bind.js",
        "compare_model.js",
        "compare_render.js",
        "labels.js",
        "labels_layer.js",
        "legacy_modal.js",
        "legacy_panels.js",
        "marks.js",
        "score_strip.js",
    ], helpers


def test_overlay_code_mapping_is_local_and_narrow():
    """行业码适配：命名纯函数 + 只认 88[01456]xxx.TI，不动全局 normalize。"""
    marks = _src(MARKS)
    assert "88[01456]" in marks, "映射前缀必须是 880/881/884/885/886"
    i = marks.index("function mapOverlayCode")
    body = marks[i:i + 600]
    assert "THS_SECTOR_TI" in body, "映射必须走那个命名常量，不写在函数里现拼"
    assert "'.SH'" in body or '".SH"' in body
    assert "mapped: true" in body and "mapped: false" in body


def test_no_new_backend_routes():
    """kline 路由集合不变，且没新写入口。"""
    from app.plugins.kline import backend as kb

    class Ctx:
        def db_read(self, name):
            raise AssertionError("no db in register")

    router = kb.register(Ctx())
    paths = {r.path for r in router.routes}
    assert paths == {
        "/bars/{ts_code}",
        "/quote/{ts_code}",
        "/bg/{ts_code}",
        "/intraday/{ts_code}",
        "/quote5/{ts_code}",
        "/volume_profile/{ts_code}",
        "/volume_ticks/{ts_code}",
        "/intraday_multi/{ts_code}",
        "/sparks",
    }, paths
    be = _src(PLUGIN / "backend.py")
    for bad in ("@router.post", "@router.put", "@router.delete"):
        assert bad not in be, f"后端不许出现写路由 {bad}"


KI = PLUGIN


def _manifest_version() -> str:
    return str(json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))["version"])


def _kline_frontend_sources():
    files = [KI / "frontend.js"] + sorted((KI / "frontend").glob("*.js"))
    for f in files:
        yield f, _src(f)


def test_every_intra_kline_import_carries_manifest_version():
    """入口被 shell 以 ?v=manifest.version 加载；它内部 import 的 kline 模块必须同一版本串。"""
    ver = _manifest_version()
    edge_re = re.compile(r"""from\s+['"](\.{1,2}/[^'"]+\.js)(\?v=([^'"]*))?['"]""")
    edges = 0
    for f, src in _kline_frontend_sources():
        for m in edge_re.finditer(src):
            edges += 1
            spec, q, v = m.group(1), m.group(2), m.group(3)
            assert q, f"{f.name}: import {spec} 没有 ?v= 版本串"
            assert v == ver, f"{f.name}: import {spec} 版本 {v} != manifest {ver}"
    assert edges >= 5, f"应有至少 5 条 kline 内部 import，实际 {edges}"


def test_entry_and_shell_use_same_version_source():
    """shell 用 manifest.version 拼入口 URL；这里守住「唯一版本源」= plugin.json。"""
    shell = _src(PLUGIN.parents[2] / "app" / "web" / "shell.js")
    assert "?v=" in shell and "plugin.version" in shell, "shell 应继续用 manifest 版本做入口版本"
    m = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))
    assert re.match(r"^\d+\.\d+\.\d+$", str(m["version"])), "manifest 版本应为语义化字符串"


def test_no_new_revision_constant_to_drift():
    """不引入第二个版本常量：静态 import 无法消费运行时常量，多一份只会多一处漂移。"""
    for f, src in _kline_frontend_sources():
        assert "KLINE_FRONTEND_REVISION" not in src, f"{f.name} 出现了第二份版本常量"


def test_score_strip_module_contract():
    """2026-12-09：K 线弹窗 v5 打分与要点提示条自注册契约（零裸 hex/rgba、404 降级、非个股过滤）。"""
    strip = FRONTEND / "score_strip.js"
    assert strip.is_file(), "缺少 frontend/score_strip.js"
    src = _src(strip)
    legacy = _src(FRONTEND / "legacy_modal.js")
    ver = _manifest_version()
    assert f"import './score_strip.js?v={ver}';" in legacy, "legacy_modal.js 未按 manifest 版本引入 score_strip.js"
    assert "const HAS_DOM =" in src, "score_strip.js 缺少 Node 安全闸 HAS_DOM"
    assert "/api/p/score/hints_map?codes=" in src, "score_strip.js 未按单票拉取 /api/p/score/hints_map?codes="
    assert "res.status === 404" in src and "_disabled = true" in src, "缺少 score 插件缺失(404)静默降级"
    assert "export function isStockSymbol(" in src, "缺少非个股过滤纯函数 isStockSymbol"
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", src), "score_strip.js 出现裸 hex 色值"
    assert not re.findall(r"rgba?\([^)]*\)", src), "score_strip.js 出现裸 rgb/rgba 色值"
