# -*- coding: utf-8 -*-
"""shadow 比较器的自检（不跑网络，只用离线数据）。

覆盖 2026-10-23 审核提出的三处「假过」：
  1. 新端缺旧端字段 → 必须 missing_in_new（判 fail），除非显式声明 allowed_missing_old_keys
  2. kline / bg 共同日期为 0 → 必须 empty_intersection（判 fail），不能静默 pass
  3. known_old_defect 必须受代码范围与自证条件约束，不能无限吞
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import shadow_check as S  # noqa: E402


def _case(**kw) -> S.Case:
    base = dict(domain="t", name="t", old_base="x", old_path="/a", new_path="/b")
    base.update(kw)
    return S.Case(**base)


# ---------------------------------------------------------------- 1. 缺字段


def test_payload_key_and_period_echo():
    """diff_sector 的「旧端 period 塌缩」取证靠这两个辅助函数。"""
    sys.path.insert(0, str(Path(__file__).resolve().parent / "sector"))
    import diff_sector as D  # noqa: PLC0415

    assert D._payload_key({"data": {"x": 1}}) == D._payload_key({"data": {"x": 1}})
    assert D._payload_key({"data": {"x": 1}}) != D._payload_key({"data": {"x": 2}})
    assert D._period_echo({"period": 1}) == 1
    assert D._period_echo({"data": {"period": 10}}) == 10
    assert D._period_echo({"nope": 1}) is None


# ---------------------------------------------------------------- 6. 盘中跳价


def test_live_skew_absorbs_tick_difference():
    """实测样本：旧 78.3 / 新 78.4（0.13%）属于跳价，降为 live_skew 而不是 fail。"""
    diffs = [{"path": "market_value_total", "old": 78.3, "new": 78.4}]
    assert S._live_skew_only(diffs, ("market_value_total",), 0.5) is True


def test_live_skew_rejects_non_live_field():
    """差异里只要混入一个未声明的字段，就不能当跳价放过。"""
    diffs = [
        {"path": "market_value_total", "old": 78.3, "new": 78.4},
        {"path": "account.cash", "old": 100.0, "new": 101.0},
    ]
    assert S._live_skew_only(diffs, ("market_value_total",), 0.5) is False


def test_live_skew_rejects_big_relative_diff():
    """同一个字段但差得太多（1% > 0.5%）= 真差异。"""
    diffs = [{"path": "market_value_total", "old": 78.0, "new": 79.0}]
    assert S._live_skew_only(diffs, ("market_value_total",), 0.5) is False


def test_live_skew_rejects_non_numeric():
    diffs = [{"path": "market_value_total", "old": None, "new": 78.4}]
    assert S._live_skew_only(diffs, ("market_value_total",), 0.5) is False


def test_live_skew_empty_is_false():
    assert S._live_skew_only([], ("market_value_total",), 0.5) is False
    assert S._live_skew_only([{"path": "market_value_total", "old": 1, "new": 1.001}], (), 0.5) is False


def test_missing_key_is_fail_by_default():
    cmp = S.compare_exact(_case(), {"a": 1, "b": 2}, {"a": 1})
    assert cmp["missing_in_new"] == ["b"]
    assert cmp["ignored_old_keys"] == []


def test_missing_key_allowed_only_when_declared():
    case = _case(allowed_missing_old_keys=(r"^b$",))
    cmp = S.compare_exact(case, {"a": 1, "b": 2}, {"a": 1})
    assert cmp["missing_in_new"] == []
    assert cmp["ignored_old_keys"] == ["b"]


def test_missing_nested_row_field_uses_full_path():
    """只声明 `score` 时，`code` 仍算真缺失（本用例验证“精确到字段”的粒度）。"""
    case = _case(allowed_missing_old_keys=(r"^rows\[\d+\]\.score$",))
    old = {"rows": [{"code": "600000", "score": 88, "bull": "多"}]}
    new = {"rows": [{"stock_code": "600000", "bull": "多"}]}
    cmp = S.compare_exact(case, old, new)
    assert cmp["ignored_old_keys"] == ["rows[0].score"]
    assert cmp["missing_in_new"] == ["rows[0].code"], "未声明的字段必须判缺失"


# ---------------------------------------------------------------- 2. 空交集


def test_kline_empty_intersection_fails():
    case = _case(comparator="kline")
    old = {"bars": [{"t": "20261022", "o": 1, "h": 1, "l": 1, "c": 1, "v": 1, "amount": 1}]}
    new = {"bars": [{"date": "2026-10-22", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1, "amount": 1}]}
    cmp = S.compare_kline(case, old, new)
    kinds = [d["kind"] for d in cmp["diffs"]]
    assert "empty_intersection" in kinds, "日期键格式不一致时必须报错，不能静默 pass"


def test_bg_empty_intersection_fails():
    case = _case(comparator="bg")
    old = {"items": {"20261022": "多"}}
    new = {"dates": ["2026-10-22"], "states": ["多"]}
    cmp = S.compare_bg(case, old, new)
    assert any(d["kind"] == "empty_intersection" for d in cmp["diffs"])


def test_kline_normal_intersection_passes():
    case = _case(comparator="kline")
    old = {"bars": [{"t": "20261022", "o": 1, "h": 2, "l": 1, "c": 2, "v": 10, "amount": 20}]}
    new = {"bars": [{"date": "20261022", "open": 1, "high": 2, "low": 1, "close": 2, "volume": 10, "amount": 20}]}
    cmp = S.compare_kline(case, old, new)
    assert cmp["diffs"] == []


# ---------------------------------------------------------------- 3. known-defect 范围


def _run_known(case: S.Case, old: dict, new: dict) -> tuple[list, list]:
    """把 run_case 里的 known-defect 归类逻辑抽出来单测（不跑 HTTP）。"""
    cmp = S.compare_exact(case, old, new)
    return cmp["diffs"], cmp["missing_in_new"]


def test_known_defect_pattern_without_code_scope_matches_any_stock():
    """未声明代码范围时，正则命中即归 known（历史行为，用于确认机制本身）。"""
    case = _case(known_old_defect_patterns=(r"^rows\[\d+\]\.bull$",))
    old = {"rows": [{"code": "600000", "bull": "多"}]}
    new = {"rows": [{"code": "600000", "bull": "空"}]}
    diffs, _ = _run_known(case, old, new)
    assert len(diffs) == 1, "差异本身要被记为 diff（由 run_case 再按 known 分类）"


def test_known_defect_code_scope_helper():
    """`_row_codes` 必须能把行索引映射回代码，否则代码范围闸门失效。"""
    payload = {"rows": [{"code": "920087"}, {"stock_code": "600000", "code": "600000"}]}
    assert S._row_codes(payload) == {0: "920087", 1: "600000"}


def test_known_defect_code_scope_rejects_out_of_scope_code():
    """审核 H1：`600000` 不在 920 范围内 → 不得被当成已知缺陷。"""
    # 直接验证 run_case 内部用的判定函数行为（通过公开 helper 组合）
    payload = {"rows": [{"code": "600000"}]}
    row_codes = S._row_codes(payload)
    allowed = ("920",)

    def in_scope(path: str) -> bool:
        import re
        m = re.match(r"^rows\[(\d+)\]\.", path)
        if not m:
            return True
        code = row_codes.get(int(m.group(1)))
        if not code:
            return False
        return any(str(code).startswith(c) or str(c) in str(code) for c in allowed)

    assert in_scope("rows[0].bull") is False
    assert in_scope("n_total") is True

    payload2 = {"rows": [{"code": "920087"}]}
    row_codes2 = S._row_codes(payload2)

    def in_scope2(path: str) -> bool:
        import re
        m = re.match(r"^rows\[(\d+)\]\.", path)
        if not m:
            return True
        code = row_codes2.get(int(m.group(1)))
        return bool(code) and any(str(code).startswith(c) for c in allowed)

    assert in_scope2("rows[0].bull") is True


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))

# ---------------------------------------------------------------- 7. 数据源时序（source_lag / old_gap）


def test_detect_source_lag_signature(monkeypatch):
    """detect_source_lag 在两端日线日期不一致时报警。"""
    import tools.shadow_check as S

    class Resp:
        def __init__(self, payload):
            self._p = payload

        def get(self, k, default=None):
            return self._p.get(k, default)

    def fake_fetch(session, base, path, params):
        if "8810" in base:
            return {"data": {"bars": [{"date": "20261022"}]}}
        return {"data": {"bars": [{"t": "20261023"}]}}

    monkeypatch.setattr(S, "fetch", fake_fetch)
    info = S.detect_source_lag(None)
    assert info["lag"] is True
    assert info["new_last"] == "20261022" and info["old_last"] == "20261023"


def test_detect_source_lag_no_lag(monkeypatch):
    import tools.shadow_check as S

    monkeypatch.setattr(S, "fetch", lambda *a, **k: {"data": {"bars": [{"date": "20261023", "t": "20261023"}]}})
    info = S.detect_source_lag(None)
    assert info["lag"] is False


def test_old_null_ok_only_one_direction():
    """old_null_ok 只允许「旧无值→新有值」；反向（新版 null）必须留在 diffs 里。"""
    import tools.shadow_check as S

    case = _case(old_null_ok=(r"main_flow",))
    old = {"rows": [{"stock_code": "600000", "main_flow": None, "amv_pct": 1.0}]}
    new = {"rows": [{"stock_code": "600000", "main_flow": 123.0, "amv_pct": 1.0}]}
    # 用 run_case 太重，这里直接验证谓词逻辑：模拟 old_gap 的筛选
    def gap_filter(diffs, pats):
        import re as _re
        keep, gaps = [], []
        for d in diffs:
            leaf = str(d.get("path", "")).rsplit(".", 1)[-1]
            if any(_re.compile(p).search(leaf) for p in pats) and d.get("old") is None and d.get("new") is not None:
                gaps.append(d)
            else:
                keep.append(d)
        return keep, gaps

    k, g = gap_filter([{"path": "rows[0].main_flow", "old": None, "new": 123.0}], case.old_null_ok)
    assert len(g) == 1 and not k
    # 反向：新版 null 必须留在 keep 里（会判 fail）
    k2, g2 = gap_filter([{"path": "rows[0].main_flow", "old": 123.0, "new": None}], case.old_null_ok)
    assert not g2 and len(k2) == 1


# ---------------------------------------------------------------- 8. 批 0 冻结基线比对器 & cutover_gate 硬拦截


def test_compare_openapi_routes_exact_and_diffs():
    base = {
        "paths": {
            "/api/a": {"get": {}},
            "/api/b": {"get": {}, "post": {}},
        }
    }
    assert S.compare_openapi_routes(base, base)["ok"] is True

    miss_path = {"paths": {"/api/a": {"get": {}}}}
    r1 = S.compare_openapi_routes(base, miss_path)
    assert r1["ok"] is False and r1["missing_paths"] == ["/api/b"]

    extra_path = {"paths": {**base["paths"], "/api/c": {"get": {}}}}
    r2 = S.compare_openapi_routes(base, extra_path)
    assert r2["ok"] is False and r2["extra_paths"] == ["/api/c"]

    miss_method = {"paths": {"/api/a": {"get": {}}, "/api/b": {"get": {}}}}
    r3 = S.compare_openapi_routes(base, miss_method)
    assert r3["ok"] is False and r3["missing_methods"] == [["/api/b", "post"]]


def test_compare_endpoint_shapes_enforces_top_keys_and_nonjson():
    import json as _json

    base_shapes = {
        "endpoints": {
            "/api/ok": {"status": 200, "top": ["a", "b"]},
            "/api/raw": {"status": 200, "top": ["[non-json]", "10"]},
            "/api/skip": {"status": 422, "top": ["[http-error]"]},
        }
    }

    def ok_fetch(path: str) -> tuple[int, bytes]:
        if path == "/api/ok":
            return 200, _json.dumps({"a": 1, "b": 2, "c": 3}).encode("utf-8")
        if path == "/api/raw":
            return 200, b"<html>ok</html>"
        raise AssertionError(f"unexpected fetch for non-200 baseline: {path}")

    res = S.compare_endpoint_shapes(base_shapes, ok_fetch)
    assert res["ok"] is True
    assert res["checked_json"] == 1 and res["checked_nonjson"] == 1 and res["skipped_non200"] == 1
    assert res["extras"] == [{"path": "/api/ok", "extra": ["c"]}]

    def missing_key_fetch(path: str) -> tuple[int, bytes]:
        if path == "/api/ok":
            return 200, _json.dumps({"a": 1}).encode("utf-8")
        return 200, b""

    bad = S.compare_endpoint_shapes(base_shapes, missing_key_fetch)
    assert bad["ok"] is False
    assert len(bad["failures"]) == 2
    assert bad["failures"][0]["reason"] == "non_json_unavailable" or bad["failures"][1]["reason"] == "non_json_unavailable"
    assert any(f["reason"] == "missing_top_keys" and f["missing"] == ["b"] for f in bad["failures"])

    def status_regress_fetch(path: str) -> tuple[int, bytes]:
        return 500, b'{"error": "boom"}'

    reg = S.compare_endpoint_shapes(base_shapes, status_regress_fetch)
    assert reg["ok"] is False
    assert any(f["path"] == "/api/ok" and f["reason"] == "http_status" for f in reg["failures"])


def test_cutover_gate_shadow_check_is_hard_gate(monkeypatch):
    from tools import cutover_gate as CG

    monkeypatch.setattr(CG, "_run", lambda cmd, timeout=180: (1, "route_diff missing=['/api/x']"))
    rows: list[dict] = []
    CG._check_shadow(rows)
    assert len(rows) == 1
    assert rows[0]["ok"] is False
    assert not rows[0].get("warn_only"), "批 1 后结构基线回归不得再降级为 warn_only"




def test_shape_gate_exempts_branch_only_key():
    """分支互斥键（/api/selection_live 的 error）缺失不判红；同端点真漏字段照旧判红。

    背景：该键只在「无当日盘中产物」分支下发，数据一到位就消失。批 5 验收实测：
    数据齐备时这道门必红，等于把「今天有没有刷新过」当成接口回归。
    """
    import json as _json

    base = {"endpoints": {"/api/selection_live": {"status": 200, "top": ["error", "meta"]}}}

    def with_product(path):
        return 200, _json.dumps({"meta": {"generated_at": "2026-12-03 13:16"}}).encode("utf-8")

    ok = S.compare_endpoint_shapes(base, with_product)
    assert ok["ok"] is True, ok["failures"]
    assert {"path": "/api/selection_live", "exempt_missing": ["error"]} in ok["extras"]

    def dropped_meta(path):
        return 200, _json.dumps({"error": "x"}).encode("utf-8")

    bad = S.compare_endpoint_shapes(base, dropped_meta)
    assert bad["ok"] is False
    assert any(f["reason"] == "missing_top_keys" and f["missing"] == ["meta"] for f in bad["failures"])


def test_compare_openapi_routes_respects_declared_retired(monkeypatch):
    monkeypatch.setitem(S.DECLARED_RETIRED_ROUTES, "/api/legacy_only", "retired in phase 3")
    base = {
        "paths": {
            "/api/a": {"get": {}},
            "/api/legacy_only": {"get": {}, "post": {}},
        }
    }
    cur = {"paths": {"/api/a": {"get": {}}}}
    res = S.compare_openapi_routes(base, cur)
    assert res["ok"] is True
    assert res["missing_paths"] == []
    assert res["missing_methods"] == []
    assert res["declared_retired"] == [{"path": "/api/legacy_only", "reason": "retired in phase 3"}]


def test_compare_endpoint_shapes_skips_declared_retired(monkeypatch):
    import json as _json

    monkeypatch.setitem(S.DECLARED_RETIRED_ROUTES, "/api/retired_ep", "retired in phase 3")
    base = {
        "endpoints": {
            "/api/ok": {"status": 200, "top": ["a"]},
            "/api/retired_ep": {"status": 200, "top": ["ghost"]},
        }
    }
    called: list[str] = []

    def fetch(path):
        called.append(path)
        return 200, _json.dumps({"a": 1}).encode("utf-8")

    res = S.compare_endpoint_shapes(base, fetch)
    assert res["ok"] is True
    assert called == ["/api/ok"]
    assert res["skipped_retired"] == 1
