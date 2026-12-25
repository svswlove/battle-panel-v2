# -*- coding: utf-8 -*-
"""daxiao 插件契约测试：manifest / 路由 / 产物读取与新鲜度 / 单行同壳顶栏与双向交叉印章。"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.plugins.daxiao import backend

HERE = Path(__file__).resolve().parents[1]


def test_manifest_contract():
    doc = json.loads((HERE / "plugin.json").read_text(encoding="utf-8"))
    assert doc["manifest_version"] == 1
    assert doc["id"] == "daxiao"
    assert doc["kind"] == "domain"
    assert doc["enabled"] is True
    cards = doc["frontend"]["cards"]
    assert cards and cards[0]["id"] == "daxiao.main"
    assert cards[0]["slot"] == "main"
    # 只读：不声明任何数据库 / panel / 可写通道
    assert doc["data"]["read"] == []
    assert doc["data"]["panel"] == []
    assert doc["data"]["write"] == []
    assert doc["data"]["quotes"] is False


def test_plugin_source_has_no_data_bypass():
    """插件侧不得出现直连库/网络/写文件、跨插件 import、裸 fetch 或超 600 行文件。"""
    banned = ("urllib.request", "sqlite3.connect", "requests.get", "requests.post",
              "subprocess.", "os.system(", "open(")
    js_files = list(HERE.glob("*.js")) + list((HERE / "frontend").glob("*.js"))
    for path in list(HERE.glob("*.py")) + js_files:
        text = path.read_text(encoding="utf-8")
        assert len(text.splitlines()) <= 600, "%s 超过 600 行限制" % path.name
        for pat in banned:
            assert pat not in text, "%s 出现禁用写法 %s" % (path.name, pat)
    for js_path in js_files:
        src = js_path.read_text(encoding="utf-8")
        assert "../valuation" not in src, "%s 严禁跨插件源码 import" % js_path.name
        assert not re.search(r"\bfetch\s*\(", src), "%s 严禁裸 fetch" % js_path.name
        assert "window.confirm" not in src, "%s 严禁 window.confirm" % js_path.name
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b", src), "%s 含裸 hex" % js_path.name
        assert not re.search(r"\b(?:rgb|hsl)a?\(", src, flags=re.I), "%s 含裸 rgb/hsl" % js_path.name


def test_daxiao_redesign_ui_contracts():
    """大霄前端覆盖单行同壳顶栏、清爽 4 Tab、价值好股池三视图切换、PEG 交叉印章与九维拆解弹窗。"""
    fe = (HERE / "frontend.js").read_text(encoding="utf-8")
    helpers = (HERE / "frontend" / "helpers.js").read_text(encoding="utf-8")
    fe_all = "\n".join(p.read_text(encoding="utf-8") for p in [HERE / "frontend.js"] + sorted((HERE / "frontend").glob("*.js")))
    css = (HERE / "frontend" / "css.js").read_text(encoding="utf-8")
    sphere = (HERE / "frontend" / "sphere.js").read_text(encoding="utf-8")

    assert "export { tempOf, zoneOf" in fe, "frontend.js 必须保留纯函数导出给 Node 单测"
    assert "/api/p/valuation/data" in fe, "frontend.js 必须静默只读拉取 /api/p/valuation/data"
    assert 'dx-banner card pv-card' in fe and 'dx-banner-title-row' in fe
    for tab_label in ("底部区间", "指数位置", "价值好股池", "宏观经济"):
        assert tab_label in helpers, "TABS 缺少 %s" % tab_label
    assert "股票评分卡" not in helpers, "原独立第 4 Tab 股票评分卡应已合并进价值好股池"

    for marker in (
        "createSphere",
        "data-sim-box",
        "data-b2-sum",
        "data-b3-sum",
        "data-pool-view",
        "data-peg-cross",
        "data-score-detail",
        "showScoreModal",
        "深市主板",
        "data-open-kline",
        "指数相对位置",
        "宏观经济",
        "data-macro-body",
        "data-act=\"b2-sandbox\"",
    ):
        assert marker in fe_all, "daxiao 前端缺少重做契约: %s" % marker

    for css_marker in (".dx-banner", ".dx-tabs-bar", ".dx-peg-badge", ".dx-thermo-track", ".dx-sphere-stage", ".dx-score-grid", ".dx-modal-card", ".dx-macro-grid", ".dx-macro-card"):
        assert css_marker in css, "css.js 缺少样式: %s" % css_marker

    assert "export function createSphere" in sphere
    assert "cancelAnimationFrame" in sphere


def test_daxiao_t2d_motion_typography_and_container_queries():
    """T2D 契约：禁在 .dx-root 开 container-type（保护 fixed .dx-modal-scrim），.dx-pane 开启容器查询，动效双通道归零且字阶 >= 0.675rem。"""
    css = (HERE / "frontend" / "css.js").read_text(encoding="utf-8")
    root_rule = css.split(".dx-root{", 1)[1].split("}", 1)[0]
    pane_rule = css.split(".dx-pane{", 1)[1].split("}", 1)[0]
    pane_on_rule = css.split(".dx-pane.on{", 1)[1].split("}", 1)[0]

    assert "container-type" not in root_rule, "严禁在 .dx-root 上加 container-type（会截断 position:fixed .dx-modal-scrim）"
    assert "container-type:inline-size" in pane_rule.replace(" ", "")
    assert "var(--ease-out)" in pane_on_rule and "--ease-press" not in pane_on_rule

    # 双降级通道补齐 .dx-fac、range slider thumb、.dx-fav-btn
    userfx_lines = [ln for ln in css.splitlines() if 'html[data-userfx="off"]' in ln]
    reduced_block = css.split("prefers-reduced-motion", 1)[1]
    for sel in (".dx-fac", "::-webkit-slider-thumb", ".dx-fav-btn"):
        assert any(sel in ln and "transition:none" in ln.replace(" ", "") for ln in userfx_lines), f"userfx=off 漏降级: {sel}"
        assert sel in reduced_block and "transition:none" in reduced_block.replace(" ", ""), f"prefers-reduced-motion 漏降级: {sel}"

    # 柔和描边收敛噪声
    chip_rule = css.split(".dx-chip{", 1)[1].split("}", 1)[0]
    cat_rule = css.split(".dx-cat-pill,.dx-sig-badge{", 1)[1].split("}", 1)[0]
    assert "var(--line-soft)" in chip_rule
    assert "var(--line-soft)" in cat_rule

    # 容器查询覆盖 5->3->2->1 因子列与各双栏舞台
    assert "@container" in css
    for cq_target in (
        "repeat(3,minmax(0,1fr))",
        "repeat(2,minmax(0,1fr))",
        ".dx-mp-main",
        ".dx-sphere-wrap",
        ".dx-sim-grid",
        ".dx-macro-grid",
    ):
        assert cq_target in css, f"@container 缺少自适应目标: {cq_target}"

    # 字阶底线：所有 rem 字号 >= 0.675rem
    for js_path in [HERE / "frontend.js"] + sorted((HERE / "frontend").glob("*.js")):
        src = js_path.read_text(encoding="utf-8")
        for m in re.finditer(r"font-size\s*:\s*([0-9.]+)rem\b", src):
            val = float(m.group(1))
            assert val >= 0.675, f"{js_path.name} 存在低于 0.675rem 的超微字号: {val}rem"


def test_daxiao_js_unit_tests_pass():
    """Node 纯函数与 JSDOM 交互测试随 pytest 门禁一起跑。"""
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js 未安装，跳过 daxiao_units.mjs")
    mjs = HERE / "tests" / "js" / "daxiao_units.mjs"
    res = subprocess.run([node_bin, str(mjs)], capture_output=True, text=True, encoding="utf-8")
    assert res.returncode == 0, "daxiao_units.mjs 失败:\n%s\n%s" % (res.stdout, res.stderr)


class _Clock:
    def __init__(self, d8="20261120"):
        self._d8 = d8

    def expected_data_date8(self, now=None):
        return self._d8


class _Ctx:
    def __init__(self, data_dir, d8="20261120"):
        self.data_dir = str(data_dir)
        self.trade_clock = _Clock(d8)


def _artifact(as_of="2026-11-20", div_as_of="20260820"):
    return {
        "schema": 1,
        "plugin": "daxiao",
        "generated_at": "2026-11-23 01:10:00",
        "branch1": {"as_of": as_of, "temp": 37.74},
        "branch2": {"as_of": as_of, "rows": []},
        "branch3": {"as_of": as_of + " 16:14", "quote_date": as_of.replace("-", ""),
                    "div_as_of": div_as_of, "value_window": "2018-01-02", "count": 0, "value_errors": 0},
        "branch4": {"as_of": as_of.replace("-", ""), "count": 0, "rows": []},
    }


def test_register_routes():
    router = backend.register(_Ctx("."))
    paths = {getattr(r, "path", "") for r in router.routes}
    assert "/latest" in paths
    assert "/meta" in paths


def test_missing_artifact_is_not_an_error(tmp_path):
    ctx = _Ctx(tmp_path)
    assert backend.load_artifact(ctx) is None
    meta = backend.build_meta(ctx)
    assert meta["ok"] is True
    assert meta["available"] is False
    assert "jzz_build.py" in meta["reason"]


def test_meta_freshness(tmp_path):
    (tmp_path / "latest.json").write_text(json.dumps(_artifact()), encoding="utf-8")
    ctx = _Ctx(tmp_path)
    meta = backend.build_meta(ctx)
    assert meta["ok"] is True and meta["available"] is True
    b = meta["branches"]
    assert b["branch1"]["stale"] is False
    assert b["branch2"]["stale"] is False
    assert b["branch3"]["stale"] is False
    # 股息率样本 2026-08-20 落后应看交易日 → 单独标滞后
    assert b["branch3"]["div_stale"] is True
    assert b["branch3"]["div_gap_days"] == 92
    assert b["branch4"]["stale"] is False


def test_meta_marks_stale_when_older(tmp_path):
    (tmp_path / "latest.json").write_text(json.dumps(_artifact(as_of="2026-11-19")), encoding="utf-8")
    meta = backend.build_meta(_Ctx(tmp_path))
    assert meta["branches"]["branch1"]["stale"] is True
    assert meta["branches"]["branch1"]["gap_days"] == 1


def test_bad_schema_rejected(tmp_path):
    (tmp_path / "latest.json").write_text(json.dumps({"schema": 2}), encoding="utf-8")
    meta = backend.build_meta(_Ctx(tmp_path))
    assert meta["ok"] is False
    assert "schema" in meta["reason"]


def test_d8_normalization():
    assert backend._d8("2026-11-20 16:14") == "20261120"
    assert backend._d8("20261120") == "20261120"
    assert backend._d8("") is None
    assert backend._d8("abc") is None
