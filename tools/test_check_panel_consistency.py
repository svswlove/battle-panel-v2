# -*- coding: utf-8 -*-
"""check_panel_consistency 单测（覆盖盘中/盘后 C1 不变量、battle_plan 退役与错账拦截）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import check_panel_consistency as C  # noqa: E402


def _seed(panel_dir: Path, *, regime_date: str, regime_state: str, cap_td: str, cap_regime: str,
          live_td: str, live_state: str) -> None:
    panel_dir.mkdir(parents=True, exist_ok=True)
    (panel_dir / "amv_regime_latest.json").write_text(json.dumps({
        "date": regime_date, "state": regime_state, "amv": 150000.0, "ma10": 135000.0,
    }), encoding="utf-8")
    (panel_dir / "position_cap_latest.json").write_text(json.dumps({
        "trade_date": cap_td, "regime": cap_regime, "final_pct": 80, "cap_amount": 400000.0,
    }), encoding="utf-8")
    (panel_dir / "amv_live.json").write_text(json.dumps({
        "trade_date": live_td, "state_date": live_state, "asof": f"{live_td} 15:00:00",
    }), encoding="utf-8")


def test_intraday_pass_without_battle_plan(tmp_path: Path) -> None:
    """盘中：live.state_date == regime.date < live.trade_date == cap.trade_date；缺 battle_plan 也 PASS。"""
    p = tmp_path / "panel"
    _seed(p, regime_date="2026-12-01", regime_state="多",
          cap_td="2026-12-02", cap_regime="多",
          live_td="2026-12-02", live_state="2026-12-01")
    out = C.run(p)
    assert out["verdict"] == "PASS" and out["exit_code"] == 0, out
    assert not any(it["id"].startswith(("A", "D")) or it["id"] == "B2" for it in out["items"])


def test_intraday_prev_close_cap_passes(tmp_path: Path) -> None:
    """盘中：live.trade_date 已切今日，position_cap 与 regime 仍停在上一收盘日 → C1/C2/C3 全 PASS。"""
    p = tmp_path / "panel"
    _seed(p, regime_date="2026-12-02", regime_state="多",
          cap_td="2026-12-02", cap_regime="多",
          live_td="2026-12-03", live_state="2026-12-02")
    out = C.run(p)
    assert out["verdict"] == "PASS" and out["exit_code"] == 0, out


def test_intraday_stale_cap_fails_c2(tmp_path: Path) -> None:
    """盘中若 position_cap 落后于 state_date（前前日），C2 必须报 FAIL。"""
    p = tmp_path / "panel"
    _seed(p, regime_date="2026-12-02", regime_state="多",
          cap_td="2026-11-30", cap_regime="多",
          live_td="2026-12-03", live_state="2026-12-02")
    out = C.run(p)
    assert out["verdict"] == "FAIL" and out["exit_code"] == 1
    assert any(it["id"] == "C2" and it["status"] == "FAIL" for it in out["items"])


def test_postclose_pass(tmp_path: Path) -> None:
    """盘后：regime.date 已推进至 live.trade_date 且 state_date 为前收日 → C1/C2/C3 全 PASS。"""
    p = tmp_path / "panel"
    _seed(p, regime_date="2026-12-02", regime_state="多",
          cap_td="2026-12-02", cap_regime="多",
          live_td="2026-12-02", live_state="2026-12-01")
    out = C.run(p)
    assert out["verdict"] == "PASS" and out["exit_code"] == 0, out


def test_c1_real_mismatch_fails(tmp_path: Path) -> None:
    """live.state_date 与 live.trade_date 都不等于 regime.date → FAIL。"""
    p = tmp_path / "panel"
    _seed(p, regime_date="2026-11-28", regime_state="多",
          cap_td="2026-12-02", cap_regime="多",
          live_td="2026-12-02", live_state="2026-12-01")
    out = C.run(p)
    assert out["verdict"] == "FAIL" and out["exit_code"] == 1
    assert any(it["id"] == "C1" and it["status"] == "FAIL" for it in out["items"])


def test_b1_and_c2_mismatch_fail(tmp_path: Path) -> None:
    p = tmp_path / "panel"
    _seed(p, regime_date="2026-12-02", regime_state="空",
          cap_td="2026-12-01", cap_regime="多",
          live_td="2026-12-02", live_state="2026-12-01")
    out = C.run(p)
    assert out["verdict"] == "FAIL" and out["exit_code"] == 1
    statuses = {it["id"]: it["status"] for it in out["items"]}
    assert statuses["B1"] == "FAIL" and statuses["C2"] == "FAIL"


def test_default_json_out_of_tools_dir() -> None:
    assert "tools" not in C.DEFAULT_JSON.parts
    assert C.DEFAULT_JSON.name == "consistency_result.json"
