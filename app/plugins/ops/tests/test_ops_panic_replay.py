# -*- coding: utf-8 -*-
"""ops/panic_calc 回放态 sim.panic_live 钩子与零耦合热插拔回退单测。"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import contract as core_contract  # noqa: E402
from app.core import paths as core_paths  # noqa: E402
from app.core.contract import PluginContext, SimContext, validate_manifest  # noqa: E402
from app.core.sim_clock import use_sim_context  # noqa: E402
from app.plugins.ops import panic_calc  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]


class _StubQuotes:
    def call(self, *_a: Any, **_k: Any) -> Any:
        raise AssertionError("回放态绝不允许触发实盘行情调用")


def _make_ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PluginContext:
    panel_dir = tmp_path / "panel"
    panel_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setitem(core_paths.READABLE_PANEL, "panic_breadth", panel_dir / "panic_breadth.json")
    manifest = validate_manifest(
        json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8")), PLUGIN_DIR
    )
    ctx = PluginContext(manifest)
    panic_calc.reset_cache()
    panic_calc.bind_ctx(ctx)
    return ctx


def _series_doc(dates: List[str]) -> Dict[str, Any]:
    rows = []
    for i, d8 in enumerate(dates):
        rows.append({
            "date": d8,
            "up": 2100 + i * 5,
            "down": 2900 - i * 5,
            "limit_down": 12 + (i % 5),
            "limit_up": 45 + (i % 7),
            "up_pct": round((2100 + i * 5) / 5000.0 * 100.0, 4),
            "limit_down_pct": round((12 + (i % 5)) / 5000.0 * 100.0, 4),
            "median_pct": round(-0.5 + (i % 5) * 0.2, 4),
            "q_limit_down": 55.0,
            "q_limit_down_count": 52.0,
            "q_up": 42.0,
            "q_median": 45.0,
            "panic": round(40.0 + (i % 10), 2),
            "state": "正常",
            "amount": 1.2e12,
        })
    return {"meta": {"count": len(rows)}, "series": rows}


def test_panic_replay_hook_active_intraday_and_no_future_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """盘中回放（10:30）：触发 sim.panic_live 钩子，入参 store_doc 严格 <= T-1（绝不泄露当日或未来行）。"""
    ctx = _make_ctx(tmp_path, monkeypatch)
    monkeypatch.setattr(panic_calc, "stage", lambda: {"date": "20261022", "label": "分歧"})

    seen: Dict[str, Any] = {}

    def _fake_panic_live(store_doc: Dict[str, Any], stage_info: Any, legacy: Any, sim_ctx: Any) -> Dict[str, Any]:
        seen["dates"] = [r["date"] for r in store_doc.get("series", [])]
        seen["stage"] = stage_info
        seen["has_legacy_api"] = all(hasattr(legacy, s) for s in ("score_row", "state_of", "panic_score", "WINDOW"))
        seen["as_of_date"] = getattr(sim_ctx, "as_of_date", "")
        seen["as_of_time"] = getattr(sim_ctx, "as_of_time", "")
        return {
            "ok": True,
            "asof": "2026-10-23 10:30:00",
            "trade_date": "20261023",
            "mode": "live",
            "live": True,
            "source": "sim:eltdx-1m(2d)",
            "window": legacy.WINDOW,
            "value": 18.4,
            "state": "冰点",
            "items": [
                {"key": "limit_down", "label": "跌停占比", "unit": "%", "value": None, "count": None, "percentile": None},
                {"key": "up_ratio", "label": "上涨占比", "unit": "%", "value": 19.5, "count": 980, "percentile": 15.2},
                {"key": "median", "label": "全A中位涨跌", "unit": "%", "value": -1.85, "count": None, "percentile": 21.6},
                {"key": "amount", "label": "量能（成交额/昨日）", "unit": "×", "value": 1.12, "count": None,
                 "percentile": 68.0, "confirm": "放量确认", "kind": "forecast", "active": False, "state": "in"},
            ],
            "series": [],
            "stage": stage_info,
            "volume": {"ratio": 1.12, "kind": "forecast", "state": "in"},
            "intraday_series": [
                {"t": "09:31", "value": 24.5, "state": "冰点", "up_pct": 24.0, "limit_down_pct": None, "limit_down": None, "median_pct": -1.2},
                {"t": "10:30", "value": 18.4, "state": "冰点", "up_pct": 19.5, "limit_down_pct": None, "limit_down": None, "median_pct": -1.85},
            ],
            "note": "sim-live",
        }

    monkeypatch.setitem(core_contract._HOOKS, "sim.panic_live", _fake_panic_live)
    full_doc = _series_doc(["20261020", "20261021", "20261022", "20261023", "20261026"])
    sc = SimContext(mode="replay", session_id="u1", as_of_date="20261023", as_of_time="10:30:00")
    with use_sim_context(sc):
        res = panic_calc.payload(_StubQuotes(), store_doc=full_doc, ctx=ctx)

    assert res["ok"] is True
    assert res["mode"] == "live"
    assert res["source"] == "sim:eltdx-1m(2d)"
    assert res["value"] == 18.4
    assert len(res["intraday_series"]) == 2
    assert res["intraday_series"][0]["limit_down"] is None
    assert seen["dates"] == ["20261020", "20261021", "20261022"], "盘中不得泄露当日收盘行或未来行"
    assert seen["stage"] == {"date": "20261022", "label": "分歧"}
    assert seen["has_legacy_api"] is True
    assert seen["as_of_date"] == "20261023" and seen["as_of_time"] == "10:30:00"


def test_panic_replay_hook_close_1500_receives_today_and_blocks_future(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """收盘回放（15:00）：钩子可见 <= as_of_date（含当日落盘行），严禁泄露 > as_of_date 未来行。"""
    ctx = _make_ctx(tmp_path, monkeypatch)
    monkeypatch.setattr(panic_calc, "stage", lambda: None)
    seen_dates: List[str] = []

    def _fake_close_hook(store_doc: Dict[str, Any], _st: Any, _lg: Any, _sc: Any) -> Dict[str, Any]:
        seen_dates.extend(r["date"] for r in store_doc.get("series", []))
        return {"ok": True, "mode": "close", "trade_date": "20261023", "value": 44.0, "state": "正常", "intraday_series": []}

    monkeypatch.setitem(core_contract._HOOKS, "sim.panic_live", _fake_close_hook)
    full_doc = _series_doc(["20261021", "20261022", "20261023", "20261026", "20261027"])
    sc = SimContext(mode="replay", session_id="u2", as_of_date="20261023", as_of_time="15:00:00")
    with use_sim_context(sc):
        res = panic_calc.payload(_StubQuotes(), store_doc=full_doc, ctx=ctx)

    assert res["ok"] is True and res["mode"] == "close"
    assert seen_dates == ["20261021", "20261022", "20261023"], "15:00 可读当日落盘行，但必须截断 > 20261023 的未来行"


def test_panic_replay_without_hook_falls_back_to_t_minus_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """无 sim.panic_live 钩子（如禁用 sim 插件）：无缝回退 T-1 落盘行，零未来泄露。"""
    ctx = _make_ctx(tmp_path, monkeypatch)
    monkeypatch.setattr(panic_calc, "stage", lambda: None)
    monkeypatch.delitem(core_contract._HOOKS, "sim.panic_live", raising=False)

    full_doc = _series_doc(["20261020", "20261021", "20261022", "20261023", "20261026"])
    sc = SimContext(mode="replay", session_id="u3", as_of_date="20261023", as_of_time="10:30:00")
    with use_sim_context(sc):
        res = panic_calc.payload(_StubQuotes(), store_doc=full_doc, now_dt=datetime(2026, 10, 23, 10, 30), ctx=ctx)

    assert res["ok"] is True
    assert res["source"] == "store"
    assert res["trade_date"] == "20261022"
    assert [r["date"] for r in res["series"]] == ["20261020", "20261021", "20261022"]
    assert res["intraday_series"] == []


@pytest.mark.parametrize("bad_ret", [None, {"ok": False, "error": "no_1m"}, "raise"])
def test_panic_replay_hook_none_or_error_safely_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_ret: Any
) -> None:
    """钩子返回 None / ok=False / 抛异常时，一律安全退回 T-1 落盘行。"""
    ctx = _make_ctx(tmp_path, monkeypatch)
    monkeypatch.setattr(panic_calc, "stage", lambda: None)

    def _hook(*_a: Any) -> Any:
        if bad_ret == "raise":
            raise RuntimeError("transient error")
        return bad_ret

    monkeypatch.setitem(core_contract._HOOKS, "sim.panic_live", _hook)
    full_doc = _series_doc(["20261021", "20261022", "20261023"])
    sc = SimContext(mode="replay", session_id="u4", as_of_date="20261023", as_of_time="10:30:00")
    with use_sim_context(sc):
        res = panic_calc.payload(_StubQuotes(), store_doc=full_doc, ctx=ctx)

    assert res["ok"] is True
    assert res["source"] == "store"
    assert res["trade_date"] == "20261022"


def test_panic_calc_has_zero_sim_plugin_import() -> None:
    """热插拔硬约束：panic_calc 只能经 contract.get_hook('sim.panic_live') 探测，严禁 import sim。"""
    src = (PLUGIN_DIR / "panic_calc.py").read_text(encoding="utf-8")
    assert 'get_hook("sim.panic_live")' in src
    assert "app.plugins.sim" not in src
    assert "import sim" not in src
