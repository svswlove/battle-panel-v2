"""Hero Dual-Stage（双大窗 + 双向同步光标）与标签化工作台的前端单测。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
PLUGIN = TESTS.parent
PANEL = PLUGIN.parent.parent.parent


def _node(script: Path) -> dict:
    proc = subprocess.run(
        ["node", str(script)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120, cwd=str(PANEL),
    )
    if proc.returncode != 0:
        pytest.fail("node 执行 %s 失败：\nSTDOUT:\n%s\nSTDERR:\n%s" % (
            script.name, proc.stdout[-3000:], proc.stderr[-3000:]))
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return json.loads(lines[-1])


@pytest.fixture(scope="module")
def pure() -> dict:
    return _node(TESTS / "hero_pure.mjs")


@pytest.fixture(scope="module")
def dom_out() -> dict:
    return _node(TESTS / "hero_dom.mjs")


def test_hero_time_and_axis_mapping(pure: dict) -> None:
    t = pure["time"]
    assert t["hmValid"] is True and t["minRoundTrip"] is True
    assert t["asianXBounds"] is True and t["asianOpenRatio"] is True and t["asianInverse"] is True
    assert t["slot0"] and t["slotMid"] and t["slot121"] and t["slotEnd"]
    assert t["prePhase"] == {"slot": 0, "phase": "pre"}
    assert t["liveAmPhase"] == {"slot": 30, "phase": "live"}
    assert t["lunchPhase"] == {"slot": 120, "phase": "lunch"}
    assert t["livePmPhase"] == {"slot": 180, "phase": "live"}
    assert t["postPhase"]["phase"] == "post"
    assert t["slotRoundTrip"] is True

    ax = pure["axis"]
    assert ax["emptyFloor"] is True and ax["smallFloor"] is True
    assert ax["asymScaled"] is True
    assert ax["zeroMid"] is True and ax["topEdge"] is True and ax["botEdge"] is True


def test_hero_paths_scissors_and_vol(pure: dict) -> None:
    p = pure["paths"]
    assert p["slotMs"] == 2 and p["slotLs"] == 2
    assert p["asianMs"] == 2 and p["asianLs"] == 2
    assert p["asianEmpty"] is True
    assert p["lookupHit"] == {"t": "09:30", "pct": 0.42}
    assert p["lookupMiss"] is None

    s = pure["scissors"]
    assert s["latest"] == {"allA": 0.65, "gz2000": 1.45, "diffPp": 0.8}
    assert s["atZero"] == {"allA": 0.1, "gz2000": 0.3, "diffPp": 0.2}
    assert s["missing"] == {"allA": 0.65, "gz2000": None, "diffPp": None}
    assert s["volHasUp"] is True
    assert s["volRatio"] == 1.25
    assert s["volNoBaseRatio"] is None


def test_indexgrid_3x3_matrix_normalization(pure: dict) -> None:
    m = pure["matrix"]
    assert m["promoted"] == ["880008.SH", "399303.SZ"]
    assert m["count"] == 9
    assert m["excludesAllA"] is True and m["excludesGz2000"] is True
    assert m["includesSzComp"] is True


def test_workbench_summary_strip(pure: dict) -> None:
    wb = pure["workbench"]
    assert wb["tabs"] == ["sector", "panic", "evo", "research", "audit"]
    assert wb["stripHasPanic"] is True
    assert wb["stripHasBreadth"] is True
    assert wb["stripHasAmv"] is True
    assert wb["stripHasSignals"] is True
    assert wb["stripNoHex"] is True


def test_hero_dom_dual_stage_and_bidirectional_sync(dom_out: dict) -> None:
    init = dom_out["initial"]
    assert init["panes"] == 2
    assert init["mode"] == "intraday"
    assert init["preBandCount"] == 1
    assert init["asianLines"] == 3
    assert init["leftLines"] == 2
    assert init["volPaths"] >= 1
    assert init["klineLinks"] >= 2
    assert init["staleBadges"] >= 1
    assert init["scissorsPresent"] is True
    assert init["styleInjected"] is True

    ov = dom_out["overlay"]
    assert ov["pressed"] == "true"
    assert ov["leftLinesAfter"] == 3
    assert ov["fetched300"] is True

    sl = dom_out["syncFromLeft"]
    assert sl["lVisible"] is True and sl["rVisible"] is True
    assert sl["lTipShown"] is True and sl["rTipShown"] is True
    assert sl["lTipHasScissors"] is True and sl["rTipHasAsian"] is True

    sr = dom_out["syncFromRightPre"]
    assert sr["lVisible"] is True and sr["rVisible"] is True
    assert sr["lTipPreNote"] is True

    lv = dom_out["afterLeave"]
    assert lv["lHidden"] is True and lv["rHidden"] is True and lv["tipsHidden"] is True

    hd = dom_out["hideOneCurve"]
    assert hd["pressed"] == "false"
    assert hd["asianLinesAfterHide"] == 2

    on = dom_out["overnight"]
    assert on["mode"] == "overnight"
    assert on["preBandCount"] == 0
    assert on["seriesPills"] == 5
    assert on["linesDrawn"] == 4   # ^N225 仍保持隐藏


def test_workbench_dom_lazy_tabs(dom_out: dict) -> None:
    wb = dom_out["workbench"]
    b = wb["beforeTabs"]
    assert b["sectorVisible"] is True
    assert b["panicHidden"] is True and b["auditHidden"] is True
    assert b["selectedCount"] == 1
    assert wb["activeAfter"] == "audit"
    assert wb["activations"] == [
        {"id": "audit", "firstMount": True},
        {"id": "panic", "firstMount": True},
        {"id": "audit", "firstMount": False},
    ]
    assert wb["styleInjected"] is True
    assert wb["stripPills"] == 5


def test_file_line_counts_and_zero_bak() -> None:
    fe_dir = PLUGIN / "frontend"
    js_css_targets = [
        PLUGIN / "frontend.js",
        fe_dir / "hero_calc.js",
        fe_dir / "hero.css.js",
        fe_dir / "hero.js",
        fe_dir / "workbench.css.js",
        fe_dir / "workbench.js",
        fe_dir / "indexgrid_calc.js",
        fe_dir / "indexgrid.css.js",
        fe_dir / "indexgrid.js",
        fe_dir / "sections.js",
        fe_dir / "css.js",
    ]
    for p in js_css_targets:
        lines = len(p.read_text(encoding="utf-8").splitlines())
        assert lines <= 600, "%s 超过 600 行上限（实测 %d 行）" % (p.name, lines)
    assert not list(PLUGIN.rglob("*.bak*")), "不得存在 .bak 副本"
