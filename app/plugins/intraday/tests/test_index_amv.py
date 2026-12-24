# -*- coding: utf-8 -*-
"""宽基指数 AMV 迁移视图（index_amv*）单测与 T1–T8 主题合规守门。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from app.core.theme_guard import load_official_tokens, scan_frontend_source

TESTS = Path(__file__).resolve().parent
PLUGIN = TESTS.parent
FE = PLUGIN / "frontend"
PANEL = PLUGIN.parent.parent.parent


def _run_node(script: Path) -> dict:
    proc = subprocess.run(
        ["node", str(script)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120, cwd=str(PANEL),
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return json.loads(lines[-1])


def test_index_amv_theme_guard_zero_violations() -> None:
    official = load_official_tokens(PANEL)
    for name in ("index_amv_calc.js", "index_amv.js", "index_amv.css.js"):
        fpath = FE / name
        assert fpath.is_file(), f"缺少 {name}"
        src = fpath.read_text(encoding="utf-8")
        assert len(src.splitlines()) <= 600, f"{name} 超过 600 行上限"
        hits = scan_frontend_source(src, f"app/plugins/intraday/frontend/{name}", "intraday", official_tokens=official)
        assert not hits, f"{name} 存在主题规范违规: {hits}"


def test_index_amv_dom_interactions_and_replay_reset() -> None:
    out = _run_node(TESTS / "index_amv_dom.mjs")
    assert out["colsHiddenInAmv"] is True
    assert out["amvBarShownInAmv"] is True
    assert out["regimeText"].startswith("大盘多头 · 仓位上限 80%")
    assert out["rowsCount"] == 12
    assert out["firstRowDefault"] == "ALL"
    assert out["secondRowCode"] and out["secondRowCode"] != "ALL"
    assert out["firstRowAmvDesc"] == "ALL"
    assert out["firstRowAmvAsc"] == "ALL"
    assert out["firstRowName"] == "ALL"
    assert out["cachedNoRefetch"] is True
    assert out["noteHiddenInAmv"] is True
    assert out["forceRefetched"] is True
    assert out["noteHiddenAfterForce"] is True
    assert out["hasDetailChart"] is True
    assert out["hasRibbon"] is True
    assert out["hasClosePanel"] is True
    assert out["hasNoisyBars"] is False
    assert out["sparkSolidColored"] is True
    assert out["igAmvPathOk"] is True
    assert out["igAmvDotOk"] is True
    assert out["f5AmvLineOk"] is True
    assert out["f5AmvDotVisible"] is True
    assert out["f5AmvReadoutOk"] is True
    assert out["liveOverlayOk"] is True
    assert out["frozenOverlayOk"] is True
    assert out["hasContribBars"] is True
    assert out["hasTopStock"] is True
    assert out["win10Fetched"] is True
    assert out["selDetailTitle"] == "沪深300"
    assert out["hs300RowSel"] is True
    assert out["dpDetail"] == {"idxId": "000300.SH"}
    assert out["resetRefetched"] is True
    assert out["cssInjected"] is True
    assert out["evoClearBtnImmediate"] is True
    assert out["evoRangeDisplayAfterUp"] == "inline"
    assert out["evoRangeHasRectAfterUp"] is True
    assert out["evoRangeEventAfterUp"] is True
    assert out["evoDragSynced"] is True
    assert out["evoRangeValChanged"] is True
    assert out["evoClearBtnAfterRepaint"] is True
    assert out["evoRangeDisplayAfterRepaint"] == "inline"
    assert out["evoRangeHasRectAfterRepaint"] is True
    assert out["evoValPreservedAfterRepaint"] is True
    assert out["evoRangeClearedByEsc"] is True
    assert out["evoRangeCallbackNullOnEsc"] is True
    assert out["evoValRestoredAfterEsc"] is True
