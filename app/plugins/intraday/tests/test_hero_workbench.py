"""Hero Dual-Stage（非对称双大窗 + 双向同步光标）、3 分组吸顶工作台、3×3 K线双模与整卡挂载单测。"""

from __future__ import annotations

import json
import subprocess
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


@pytest.fixture(scope="module")
def mount_out() -> dict:
    return _node(TESTS / "mount_dom.mjs")


def test_hero_time_and_tight_range(pure: dict) -> None:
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
    assert ax["emptySpan"] is True
    assert ax["posAboveZero"] is True
    assert ax["crossContainsZero"] is True
    assert ax["topEdge"] is True and ax["botEdge"] is True and ax["midVal"] is True
    assert ax["rightFullTaller"] is True
    assert ax["ashareCount"] == 2
    assert ax["ashareDefaults"] == ["880008.SH", "AMV_ALL"]
    assert ax["asianCodes"] == ["^N225", "^KS11", "NQ=F"]
    assert ax["usCodes"] == ["^IXIC", "^GSPC", "^DJI"]
    aa = pure["amvAll"]
    assert aa["code"] == "AMV_ALL" and aa["ok"] is True and aa["len"] == 241
    assert aa["lastPct"] == 1.2 and aa["hasPath"] is True and aa["hasArea"] is True and aa["tailNull"] is True


def test_hero_paths_and_vol(pure: dict) -> None:
    p = pure["paths"]
    assert p["slotMs"] == 2 and p["slotLs"] == 2
    assert p["asianMs"] == 2 and p["asianLs"] == 2
    assert p["asianEmpty"] is True
    assert p["lookupHit"] == {"t": "09:30", "pct": 0.42}
    assert p["lookupMiss"] is None

    v = pure["vol"]
    assert v["volHasUp"] is True
    assert v["volRatio"] == 1.25
    assert v["volNoBaseRatio"] is None


def test_indexgrid_3x3_matrix_and_kline(pure: dict) -> None:
    m = pure["matrix"]
    assert m["promoted"] == ["880008.SH", "399303.SZ"]
    assert m["count"] == 9
    assert m["excludesAllA"] is True and m["excludesGz2000"] is True
    assert m["includesMicroCap"] is True
    assert m["klineTrimmed55"] is True
    assert m["klineHasPaths"] is True


def test_workbench_summary_strip_and_turnover(pure: dict) -> None:
    wb = pure["workbench"]
    assert wb["tabs"] == ["index", "sector", "penetration"]
    assert wb["stripHasPanic"] is True
    assert wb["stripHasBreadth"] is True
    assert wb["stripHasTurnoverDiff"] is True
    assert wb["stripHasAmv"] is True
    assert wb["stripNoHex"] is True
    assert wb["turnoverClosed"] is True
    assert wb["turnoverHas3Cards"] is True
    assert wb["schemeA3Cards"] is True
    assert wb["schemeAButterflyRows"] is True
    assert wb["schemeAScaleX"] is True
    assert wb["schemeAGatePass"] is True
    assert wb["schemeABrokenPill"] is True
    assert wb["schemeANoHex"] is True
    assert wb["schemeAReplaySafe"] is True


def test_hero_dom_dual_stage_and_bidirectional_sync(dom_out: dict) -> None:
    init = dom_out["initial"]
    assert init["panes"] == 2
    assert init["lTitle"] is None
    assert init["lTopDirectPills"] == 2
    assert init["lToggleButtons"] == 0
    assert init["rTitle"] == "美日韩"
    assert init["aPills"] == 2
    assert init["mode"] == "intraday"
    assert init["modeLabels"] == ["实时", "美股"]
    assert init["preBandCount"] == 1
    assert init["asianLines"] == 3
    assert init["leftLines"] == 2
    assert init["leftAmvAreaCount"] == 1
    assert init["leftZeroLines"] == 0   # 非对称紧贴范围不含 0% 时不画零轴
    assert init["volPaths"] >= 1
    assert init["staleBadges"] >= 1
    assert init["styleInjected"] is True

    kc = dom_out["toggleKc"]
    assert kc["leftLinesAfter"] == 2
    assert kc["amvVirtualSafe"] is True
    assert kc["amvNoKlineFetch"] is True

    sl = dom_out["syncFromLeft"]
    assert sl["lVisible"] is True and sl["rVisible"] is True
    assert sl["lTipShown"] is True and sl["rTipShown"] is True
    assert sl["lTipHasAmvAll"] is True
    assert sl["rTipHasAsian"] is True

    sr = dom_out["syncFromRightPre"]
    assert sr["lVisible"] is True and sr["rVisible"] is True
    assert sr["lTipPreNote"] is True

    lv = dom_out["afterLeave"]
    assert lv["lHidden"] is True and lv["rHidden"] is True and lv["tipsHidden"] is True

    hd = dom_out["hideOneCurve"]
    assert hd["pressed"] == "false"
    assert hd["asianLinesAfterHide"] == 2

    us = dom_out["usMode"]
    assert us["mode"] == "us"
    assert us["preBandCount"] == 0
    assert us["seriesCodes"] == ["^IXIC", "^GSPC", "^DJI"]
    assert us["linesDrawn"] == 3

    lc = dom_out["leftCtx"]
    assert lc["allPillsHaveCtx"] is True
    assert lc["noPillHasOpenKline"] is True
    assert lc["allLinesHaveCtx"] is True
    assert lc["focusBefore"] == {"stageCode": "880008.SH", "paneCode": "880008.SH"}

    rc = dom_out["rightCtx"]
    assert rc["allUsPillsHaveCtx"] is True
    assert rc["noUsPillHasOpenKline"] is True
    assert rc["allUsLinesHaveCtx"] is True
    assert rc["usFocusDefault"] == {
        "stageCtx": "stock",
        "stageCode": "^IXIC",
        "stageName": "纳斯达克",
        "paneCode": "^IXIC",
    }
    assert rc["usFocusSolo"] == {
        "stageCtx": "stock",
        "stageCode": "^DJI",
        "stageName": "道琼斯",
        "paneCode": "^DJI",
    }
    assert rc["allAsianPillsHaveCtx"] is True
    assert rc["noAsianPillHasOpenKline"] is True
    assert rc["allAsianLinesHaveCtx"] is True
    assert rc["asianFocusDefault"] == {
        "stageCtx": "stock",
        "stageCode": "^N225",
        "stageName": "日本",
        "paneCode": "^N225",
    }
    assert rc["asianFocusFirstVisible"] == {
        "stageCode": "^KS11",
        "stageName": "韩国",
        "paneCode": "^KS11",
    }
    assert rc["asianFocusSolo"] == {
        "stageCode": "NQ=F",
        "stageName": "纳指期货",
        "paneCode": "NQ=F",
    }
    assert rc["bubbledToShell"] is True
    assert rc["noCustomCtxDom"] is True

    hero_js = (PLUGIN / "frontend" / "hero.js").read_text(encoding="utf-8")
    hero_css = (PLUGIN / "frontend" / "hero.css.js").read_text(encoding="utf-8")
    assert "it-hero-ctx" not in hero_js and "it-hero-ctx" not in hero_css
    assert "openRightCtx" not in hero_js and "openGlobalCtx" not in hero_js

    assert dom_out["loadSeqGuard"]["finalAsof"] == "2026-12-11 14:00:00"


def test_workbench_dom_lazy_tabs(dom_out: dict) -> None:
    wb = dom_out["workbench"]
    b = wb["beforeTabs"]
    assert b["indexVisible"] is True
    assert b["sectorHidden"] is True and b["penetrationHidden"] is True
    assert b["selectedCount"] == 1
    assert wb["evoAliasOk"] is True
    assert wb["activeAfter"] == "sector"
    assert wb["activations"] == [
        {"id": "sector", "firstMount": True},
        {"id": "penetration", "firstMount": True},
        {"id": "sector", "firstMount": False},
    ]
    assert wb["styleInjected"] is True
    assert wb["stripPills"] == 4
    assert wb["hasStickyNav"] is True


def test_full_card_mount_and_no_audit(mount_out: dict) -> None:
    m = mount_out["mount"]
    assert m["hasAuditDom"] is False
    assert m["tabs"] == ["index", "sector", "penetration"]
    assert m["researchCallsBeforeOpen"] == 0
    assert m["researchCallsAfterSector"] >= 1
    assert m["trackCallsBeforeSector"] == 0
    assert m["turnoverKVOnIndex"] >= 2
    assert m["evoBoardOnly"] is True and m["evoSvgCount"] == 1
    assert m["penetrationCallsBeforeOpen"] == 0
    assert m["penetrationCallsAfterOpen"] == 1
    assert m["penetrationIdxPills"] == 7
    assert m["penetrationStyleInjected"] is True
    assert m["turnoverKV"] >= 2
    assert m["turnoverButterflyRows"] == 4
    assert m["turnoverPills"] == 3
    assert m["turnoverGateTick"] is True
    assert "intraday-turnover-css" in m["styles"]
    assert "intraday-evo-css" in m["styles"]
    assert m["heroCssInjected"] is True
    assert m["workbenchCssInjected"] is True
    assert m["heroGlobalCalled"] is True
    g = m["grid"]
    assert g["cells"] == 9 and g["kCells"] == 9
    assert g["kBarsCalls"] == 9
    assert g["kBodyFilled"] >= 9
    assert g["kYellowFilled"] == 9 and g["kWhiteFilled"] == 9
    assert g["kClickPoolLen"] == 9
    o = m["order"]
    assert o["navBeforePanels"] is True
    assert o["panicBeforeHero"] is True
    assert o["heroBeforeDpStrip"] is True
    assert o["dpStripBeforeGrid"] is True
    assert o["heroBeforeGrid"] is True
    assert o["turnoverBeforeHero"] is True
    assert o["sectorBeforeEvo"] is True


def test_file_line_counts_and_zero_bak() -> None:
    fe_dir = PLUGIN / "frontend"
    js_css_targets = [
        PLUGIN / "frontend.js",
        fe_dir / "hero_calc.js",
        fe_dir / "hero.css.js",
        fe_dir / "hero.js",
        fe_dir / "dp_strip_calc.js",
        fe_dir / "dp_strip.css.js",
        fe_dir / "dp_strip.js",
        fe_dir / "workbench.css.js",
        fe_dir / "workbench.js",
        fe_dir / "indexgrid_calc.js",
        fe_dir / "indexgrid_kline.js",
        fe_dir / "indexgrid.css.js",
        fe_dir / "indexgrid.js",
        fe_dir / "index_amv_calc.js",
        fe_dir / "index_amv.css.js",
        fe_dir / "index_amv.js",
        fe_dir / "evo.css.js",
        fe_dir / "evo_render.js",
        fe_dir / "turnover.js",
        fe_dir / "turnover.css.js",
        fe_dir / "sections.js",
        fe_dir / "css.js",
    ]
    for p in js_css_targets:
        lines = len(p.read_text(encoding="utf-8").splitlines())
        assert lines <= 600, "%s 超过 600 行上限（实测 %d 行）" % (p.name, lines)
    assert not list(PLUGIN.rglob("*.bak*")), "不得存在 .bak 副本"
    assert not (fe_dir / "audit.js").exists(), "audit.js 必须已物理删除"
    assert not (fe_dir / "audit.css.js").exists(), "audit.css.js 必须已物理删除"
