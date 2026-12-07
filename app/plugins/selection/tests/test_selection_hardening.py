"""选股池跨年分组排序与交易所后缀精确移除回归测试。"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from app.plugins.selection import backend
from app.plugins.selection.backend import SelectionPoolRemoveBody


def test_mmdd_groups_year_rollover(monkeypatch) -> None:
    class _FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 1, 4, 14, 0)

    monkeypatch.setattr(backend, "datetime", _FakeDT)
    wl = {
        "groups": [
            {"id": "sel_1230", "name": "1230", "kind": "stock"},
            {"id": "sel_1231", "name": "1231", "kind": "stock"},
            {"id": "sel_0104", "name": "0104", "kind": "stock"},
        ]
    }
    ordered = [g["name"] for g in backend._mmdd_groups(wl)]
    assert ordered == ["0104", "1231", "1230"]
    assert backend._mmdd_to_date("1231") == "2026-12-31"
    assert backend._mmdd_to_date("0104") == "2027-01-04"


def test_selection_pool_remove_respects_exchange_suffix() -> None:
    saved = {}
    pool_doc = {
        "current": "2026-11-11",
        "pools": {
            "2026-11-11": {
                "items": [{"code": "600519.SH", "name": "贵州茅台", "group": "", "sig": "", "order": 0}],
                "saved_at": "2026-11-11 10:00:00",
            }
        }
    }

    class _Ctx:
        def panel_json(self, name: str):
            return dict(pool_doc)

        def panel_write(self, name: str, doc):
            saved["doc"] = doc

    ctx = _Ctx()
    r_bad = backend.build_selection_pool_remove(ctx, SelectionPoolRemoveBody(code="600519.SZ"))
    assert r_bad["removed"] == 0
    r_ok = backend.build_selection_pool_remove(ctx, SelectionPoolRemoveBody(code="600519.SH"))
    assert r_ok["removed"] == 1
