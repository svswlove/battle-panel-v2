# -*- coding: utf-8 -*-
"""恐慌广度公开仓自包含单测（随包回退 / 纯 eltdx 构建 / seed_demo 集成）。"""
from __future__ import annotations

import ast
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app.core import paths  # noqa: E402
from app.core.arch_guard import find_forbidden_lib_usage  # noqa: E402
from app.core.contract import PluginContext, validate_manifest  # noqa: E402
from app.plugins.ops import panic_calc  # noqa: E402
from tools import seed_demo  # noqa: E402
from tools.data_sources import build_panic_breadth as builder  # noqa: E402

VALID_STATES = {"极冰", "冰点", "正常", "乐观", "过热"}


def _make_ctx() -> PluginContext:
    manifest = validate_manifest(
        {
            "manifest_version": 1,
            "id": "ops_panic_test",
            "name": "恐慌测试",
            "version": "0.1.0",
            "min_core_version": "0.1.0",
            "backend": {"module": "backend"},
            "data": {"read": [], "lib": ["panic_breadth"], "write": []},
        },
        Path("ops_panic_test"),
    )
    return PluginContext(manifest)


def _bind_vendored_panic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PluginContext:
    """强制把 panic_breadth 外部正本指向不存在路径，验证公开仓回退到 app/lib/panic_breadth.py。"""
    orig = paths.READABLE_LIB["panic_breadth"]
    patched = dict(paths.READABLE_LIB)
    patched["panic_breadth"] = paths.LibSpec(
        path=tmp_path / "missing_external" / "panic_breadth.py",
        exports=orig.exports,
    )
    monkeypatch.setattr(paths, "READABLE_LIB", patched)
    monkeypatch.delitem(sys.modules, "_panel_v2_lib_panic_breadth", raising=False)
    panic_calc.reset_cache()
    ctx = _make_ctx()
    panic_calc.bind_ctx(ctx)
    return ctx


def _trading_days(n: int, start: date = date(2026, 6, 1)) -> List[str]:
    out: List[str] = []
    d = start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.strftime("%Y%m%d"))
        d += timedelta(days=1)
    return out


def test_vendored_panic_breadth_standalone_fallback_and_hygiene(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """外部正本缺失时自动回退 app/lib/panic_breadth.py，无本机路径且无 import 期副作用。"""
    vendored = REPO / "app" / "lib" / "panic_breadth.py"
    assert vendored.is_file(), "缺少随包口径库 app/lib/panic_breadth.py"

    src = vendored.read_text(encoding="utf-8")
    assert "C:\\Users\\" not in src and "new_tdx_zyb" not in src
    assert find_forbidden_lib_usage(src) == []

    tree = ast.parse(src)
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        seg = ast.get_source_segment(src, stmt) or ""
        assert "from common.paths" not in seg, f"顶层残留 common.paths: {seg}"
        assert "sys.path" not in seg, f"顶层修改 sys.path: {seg}"

    ctx = _bind_vendored_panic(tmp_path, monkeypatch)
    spec = paths.lib_spec("panic_breadth")
    assert spec is not None and spec.path.resolve() == vendored.resolve()

    before = list(sys.path)
    lib = ctx.lib("panic_breadth")
    assert list(sys.path) == before, "加载随包口径库不得污染 sys.path"
    for sym in paths.READABLE_LIB["panic_breadth"].exports:
        assert hasattr(lib, sym), f"缺少导出符号: {sym}"


def test_build_panic_breadth_eltdx_backfill_append_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """纯 eltdx 独立模式支持 --backfill / --append（含幂等）/ --status / --dry-run，产物可直喂 panic_calc。"""
    pb_mod = builder.load_panic_lib()
    days = _trading_days(72)
    bars: Dict[str, Dict[str, Any]] = {}
    c9: Dict[str, float] = {}
    px = 1000.0
    for i, d in enumerate(days[:71]):
        if i in (45, 55, 65):
            up, down, ld, lu = 350, 4650, 150, 8
            px = round(px * 0.962, 4)
        else:
            up = 2000 + (i % 15) * 100
            down = 5000 - up
            ld = 4 + (i % 10)
            lu = 35 + (i % 20)
            px = round(px * (1.0 + ((i % 7) - 3) * 0.004), 4)
        bars[d] = {
            "up": up,
            "down": down,
            "total": 5000,
            "limit_down": ld,
            "limit_up": lu,
            "amount": 1.3e12 + (i % 5) * 1.0e11,
        }
        c9[d] = px

    monkeypatch.setattr(pb_mod, "fetch_breadth_bars_eltdx", lambda count=800: dict(bars))
    monkeypatch.setattr(pb_mod, "fetch_880009_daily", lambda count=800: dict(c9))
    monkeypatch.setattr(pb_mod, "fetch_880_snapshot", lambda: {})

    out_file = tmp_path / "panel" / "panic_breadth.json"

    # dry-run 不写盘
    assert builder.main(["--backfill", "--mode", "eltdx", "--out", str(out_file), "--dry-run"]) == 0
    assert not out_file.exists()

    # backfill 正式落盘
    assert builder.main(["--backfill", "--mode", "eltdx", "--out", str(out_file)]) == 0
    assert out_file.is_file()
    doc = json.loads(out_file.read_text(encoding="utf-8"))
    assert doc["meta"]["caliber"] == "eltdx_standalone"
    assert doc["meta"]["median_source"] == "eltdx:880009"
    series = doc["series"]
    assert len(series) == 70
    scored = [r for r in series if r.get("panic") is not None]
    assert len(scored) >= 35
    for r in scored:
        assert 0.0 <= float(r["panic"]) <= 100.0
        assert r["state"] in VALID_STATES

    # 同日 append 幂等
    last_d = series[-1]["date"]
    assert builder.main(["--append", "--mode", "eltdx", "--date", last_d, "--out", str(out_file)]) == 0
    doc_same = json.loads(out_file.read_text(encoding="utf-8"))
    assert len(doc_same["series"]) == 70

    # 次日 append 新增 1 行
    next_d = days[71]
    bars[next_d] = {"up": 2900, "down": 2100, "total": 5000, "limit_down": 6, "limit_up": 52, "amount": 1.45e12}
    c9[next_d] = round(px * 1.008, 4)
    assert builder.main(["--append", "--mode", "eltdx", "--date", next_d, "--out", str(out_file)]) == 0
    doc_next = json.loads(out_file.read_text(encoding="utf-8"))
    assert len(doc_next["series"]) == 71
    assert doc_next["series"][-1]["date"] == next_d
    assert doc_next["series"][-1]["panic"] is not None

    # status
    assert builder.main(["--status", "--out", str(out_file)]) == 0

    # 产物经随包口径库喂给 panic_calc.build_payload
    _bind_vendored_panic(tmp_path, monkeypatch)
    payload = panic_calc.build_payload(doc_next, None, None, now_dt=datetime(2026, 9, 10, 8, 0, 0))
    assert payload["ok"] is True
    assert payload["window"] == 250
    assert len(payload["items"]) == 4
    assert len(payload["series"]) >= 30


def test_seed_demo_generates_valid_panic_breadth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """seed_demo 产出含极冰点的 95 日恐慌广度演示数据，且可被 panic_calc 正常装配。"""
    demo_dir = tmp_path / "demo_ws"
    rc = seed_demo.generate(demo_dir, "2026-11-20", 20260101)
    assert rc == 0

    panic_file = demo_dir / "data" / "panel" / "panic_breadth.json"
    assert panic_file.is_file()
    doc = json.loads(panic_file.read_text(encoding="utf-8"))
    assert doc["meta"]["demo"] is True
    series = doc["series"]
    assert len(series) == 95
    scored = [r for r in series if r.get("panic") is not None]
    assert len(scored) >= 60
    assert any(float(r["panic"]) < 10.0 for r in scored), "演示序列应含至少一个极冰点（<10）"

    _bind_vendored_panic(tmp_path, monkeypatch)
    payload = panic_calc.build_payload(doc, None, None, now_dt=datetime(2026, 11, 20, 16, 0, 0))
    assert payload["ok"] is True
    assert payload["value"] is not None
    assert payload["state"] in VALID_STATES
    assert len(payload["series"]) >= 60
