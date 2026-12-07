# -*- coding: utf-8 -*-
"""daxiao 插件契约测试：manifest / 路由 / 产物读取与新鲜度。"""
from __future__ import annotations

import json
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
    """插件侧不得出现直连库/网络/写文件的写法（取数只在 tools/jzz_build.py）。"""
    banned = ("urllib.request", "sqlite3.connect", "requests.get", "requests.post",
              "subprocess.", "os.system(", "open(")
    js_files = list(HERE.glob("*.js")) + list((HERE / "frontend").glob("*.js"))
    for path in list(HERE.glob("*.py")) + js_files:
        text = path.read_text(encoding="utf-8")
        for pat in banned:
            assert pat not in text, "%s 出现禁用写法 %s" % (path.name, pat)


def test_daxiao_redesign_ui_contracts():
    """重做后的大霄前端需覆盖四大模块、3D 星图、手动测算、深市主板过滤与九维详情弹窗。"""
    fe = (HERE / "frontend.js").read_text(encoding="utf-8")
    fe_all = "\n".join(p.read_text(encoding="utf-8") for p in [HERE / "frontend.js"] + sorted((HERE / "frontend").glob("*.js")))
    css = (HERE / "frontend" / "css.js").read_text(encoding="utf-8")
    sphere = (HERE / "frontend" / "sphere.js").read_text(encoding="utf-8")

    assert "export { tempOf, zoneOf }" in fe, "frontend.js 必须保留纯函数导出给 Node 单测"
    for marker in (
        "createSphere",
        "data-sim-box",
        "data-b2-sum",
        "data-b3-sum",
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

    for css_marker in (".dx-banner", ".dx-tabs-bar", ".dx-thermo-track", ".dx-sphere-stage", ".dx-score-grid", ".dx-modal-card", ".dx-macro-grid", ".dx-macro-card"):
        assert css_marker in css, "css.js 缺少样式: %s" % css_marker

    assert "export function createSphere" in sphere
    assert "cancelAnimationFrame" in sphere


def test_daxiao_js_unit_tests_pass():
    """Node 纯函数对表测试（tempOf / zoneOf）随 pytest 门禁一起跑。"""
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
