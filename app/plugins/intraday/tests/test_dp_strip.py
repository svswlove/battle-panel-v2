# -*- coding: utf-8 -*-
"""指数全景 · 宽基 ETF 分时监控 × 龙队穿透速览（三栏一体卡）交互、纯粹口径与主题合规单测。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

PANEL = Path(__file__).resolve().parents[4]
TESTS = Path(__file__).resolve().parent


def _run_node(script: Path) -> dict:
    proc = subprocess.run(
        ["node", str(script)],
        capture_output=True, text=True, encoding="utf-8", timeout=90, cwd=str(PANEL),
    )
    if proc.returncode != 0:
        pytest.fail(f"node 执行失败：\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}")
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return json.loads(lines[-1])


def test_dp_strip_three_column_pure_huijin_and_interactions() -> None:
    out = _run_node(TESTS / "dp_strip_dom.mjs")
    assert out["idxGroupCount"] == 6, "左栏必须严格展示 6 大汇金核心宽基分组"
    assert out["stripsCount"] == 19, "左栏必须完整渲染 19 条汇金核心 ETF 240 分钟色带"
    assert out["penRowIds"] == [
        "all_a", "000300.SH", "000016.SH", "000905.SH", "000852.SH", "000688.SH", "399006.SZ"
    ], "右栏穿透率榜必须严格锁定全A+6大汇金核心宽基，不混入中证A500与中证2000"
    assert out["autoFocusName"] == "科创50ETF易方达", "初始默认应自动聚焦放量最强核心 ETF"
    assert out["surgeBandCount"] == 1, "中栏分时图必须渲染放量时段全高高亮阴影带"
    assert out["kpiValues"] == ["698.24亿", "+9.65%", "12 只"]
    assert out["afterEtfClickName"] == "沪深300ETF华泰柏", "点击单条 ETF 色带应切换中栏焦点标的"
    assert "沪深300 · 核心ETF篮子" in out["basketFocusName"], "点击左侧指数名应切换至该指数 ETF 篮子合力视图"
    assert out["toggleBackEtfName"] == "沪深300ETF华泰柏", "在篮子模式下再次点击同一指数名应切回龙头单只 ETF"
    assert out["pulseFocusName"] == "科创50ETF易方达"
    assert out["crossVisibleAfterPulse"] is True and out["stripCursVisible"] == 19 and out["tipHas0934"] is True, (
        "点击放量共振圆点应定位中栏十字线并同步打亮左侧全部 19 条色带时间游标"
    )
    assert out["crossHiddenAfterLeave"] is True, "移出卡片区域应自动隐藏十字游标"
    assert out["dateSwitchedCalled"] is True, "点击 T-1 日期按钮应携带 ?date=YYYYMMDD 拉取上一交易日分时"
    assert out["drills"] == [{"id": "000688.SH", "ok": True}], "点击右栏「精研↗」应携带盘中上下文拉起 3 年成本筹码共振舱"


def test_penetration_intraday_pit_veil_and_css_motion_fontsize_guards(tmp_path: Path) -> None:
    """回放盘中严禁泄露当日盘后官档份额与未来产物 avg20_yi；两套 CSS 零 <11px 字号与零 width 过渡。"""
    import re
    from types import SimpleNamespace
    from app.shared.plugin_kit import load_sibling_module

    pi = load_sibling_module(__file__, "app.plugins.intraday.tests", "intraday", "penetration_intraday")
    pv = load_sibling_module(__file__, "app.plugins.intraday.tests", "intraday", "penetration_view")
    pv.clear_cache()
    pi.clear_cache()

    art = {
        "schema": 1,
        "meta": {"as_of": "2026-12-25"},
        "indices": {
            "000300.SH": {
                "name": "沪深300", "short_name": "沪深300", "index_code": "000300.SH", "precision_grade": "A",
                "latest": {"date": "2026-12-15", "pen_pct": 3.55, "pctile_3y": 88.0, "index_close": 4020.0},
                "series": [
                    {"d": "2026-12-14", "p": 3.10, "aum": 3100.0, "idx": 4000.0},
                    {"d": "2026-12-15", "p": 3.55, "aum": 3550.0, "idx": 4020.0},
                ],
            }
        },
        "volume_baselines": {
            "indices": [{
                "id": "000300.SH",
                "etfs": [{"code": "510300", "ts_code": "510300.SH", "name": "沪深300ETF", "huijin_core": True, "avg20_yi": 999.9}],
            }]
        },
    }
    (tmp_path / pv.ARTIFACT).write_text(json.dumps(art, ensure_ascii=False), encoding="utf-8")

    class _PitQuotes:
        def daily_bars(self, glb: str, count: int = 30):
            return [
                {"date": "2026-12-14", "amount": 42.0e8},
                {"date": "2026-12-15", "amount": 888.0e8},  # 当日/未来日线严禁混入 PIT avg20
            ]

        def minute_bars_history(self, glb: str, d8: str):
            return [{"t": f"{d8} 10:30", "c": 4.02, "amount": 1.2e8, "pc": 4.00}] if d8 == "20261215" else []

    ctx = SimpleNamespace(data_dir=tmp_path, quotes=_PitQuotes(), trade_clock=SimpleNamespace(postclose=lambda: False))
    res = pi.build_penetration_intraday_response(
        ctx, sim_replay=True, watermark8="20261214", as_of_date="20261215", as_of_time="10:30:00"
    )
    assert res["ok"] is True and res["available"] is True
    assert res["pen_rank"]["as_of"] == "2026-12-14", "回放盘中 pen_rank 必须严格锁定 T-1 官档，绝不泄露 D 日晚间份额"
    e510300 = next(e for e in res["indices"]["000300.SH"]["etfs"] if e["code"] == "510300")
    assert e510300["avg20_yi"] == pytest.approx(42.0, abs=0.01), "回放态 avg20_yi 必须取 < D 日 PIT 日线均值，绝不泄露未来产物 999.9 亿"

    for rel in ("app/plugins/intraday/frontend/dp_strip.css.js", "app/web/shared/dragon_penetration.css.js"):
        css_txt = (PANEL / rel).read_text(encoding="utf-8")
        assert "transition: width" not in css_txt and "transition:width" not in css_txt
        assert 'data-userfx="off"' in css_txt and "prefers-reduced-motion" in css_txt
        for m in re.finditer(r"font-size\s*:\s*([0-9.]+)(px|rem)", css_txt):
            val, unit = float(m.group(1)), m.group(2)
            px = val if unit == "px" else val * 16.0
            assert px >= 11.0 - 1e-6, f"{rel} 存在低于 11px 的字号: {m.group(0)}"
