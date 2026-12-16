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


def test_selection_prefs_top30_strats_roundtrip() -> None:
    store = {}

    class _Ctx:
        def panel_json(self, name: str):
            return store.get(name)

        def panel_write(self, name: str, doc):
            store[name] = doc

    ctx = _Ctx()
    body = backend.SelectionPrefsBody(top30Strats=["B1", "B2", "B3", "砖形图"])
    res = backend.build_selection_prefs_save(ctx, body)
    assert res["ok"] is True
    got = backend.build_selection_prefs(ctx)
    assert got["top30Strats"] == ["B1", "B2", "B3", "砖形图"]

    body_def = backend.SelectionPrefsBody(top30Strats=None)
    backend.build_selection_prefs_save(ctx, body_def)
    got_def = backend.build_selection_prefs(ctx)
    assert "top30Strats" not in got_def


def test_selection_top30_strats_custom_recompute() -> None:
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    assert node, "node unavailable"
    root = Path(__file__).resolve().parents[4]
    prefs_url = (root / "app" / "plugins" / "selection" / "frontend" / "prefs.js").as_uri()
    fmt_url = (root / "app" / "web" / "shared" / "format.js").as_uri()
    # Verify prefs.js exports & logic via lightweight loader hook for /web/shared/format.js
    script = f"""
import assert from 'node:assert/strict';
import {{ register }} from 'node:module';
register('data:text/javascript,' + encodeURIComponent(`
  export async function resolve(spec, ctx, next) {{
    if (spec === '/web/shared/format.js') return {{ url: '{fmt_url}', shortCircuit: true }};
    return next(spec, ctx);
  }}
`));
const {{ createPrefsAndFilter }} = await import('{prefs_url}');
const mkRow = (code, name, extra = {{}}) => ({{
  code, code6: code.slice(0, 6), name, mcap_yi: 120, zg: {{ ok: true, t1: [], t2: [] }},
  score: {{ base: 60, grade: 'B', veto_reason: [] }}, mainline: {{ g: 'A' }}, rs_u40_ok: true, _ds: 60, _dg: 'B', _dp: 'N',
  ...extra,
}});
const S = {{
  group: '精选Top30', query: '', gradeFilter: '', pcOnly: false, mcap: {{ min: '', max: '' }},
  sort: {{ key: null, dir: 1 }}, livePct: {{}}, score: {{ state: 'none', map: {{}} }}, hints: {{ state: 'none', map: {{}} }},
  data: {{
    groups: [
      {{
        key: '精选Top30', name: '精选Top30', top30_meta: {{ tier1: 2, tier2: 0, cap: 30, mcap_min: 40 }},
        rows: [
          mkRow('600001.SH', '甲股', {{ zg_tier: 1, zg_strats: ['B1'], _ds: 72, _dg: 'A' }}),
          mkRow('600002.SH', '乙单针', {{ zg_tier: 1, zg_strats: ['单针'], _ds: 68, _dg: 'A' }}),
        ],
      }},
      {{
        key: 'B1', name: 'B1', clean_count: 2, rows: [
          mkRow('600001.SH', '甲股', {{ zg_clean: true, zg: {{ ok: true, t1: ['B1'], t2: ['B1'] }} }}),
          mkRow('600003.SH', '丙补位', {{ zg_clean: false, zg: {{ ok: true, t1: [], t2: ['B1'] }}, _ds: 64, _dg: 'B' }}),
          mkRow('600004.SH', '丁高位X', {{ zg_clean: false, zg: {{ ok: true, t1: [], t2: ['B1'] }}, _dp: 'X', _ds: 90, _dg: 'A' }}),
        ],
      }},
      {{ key: '单针', name: '单针', clean_count: 1, rows: [mkRow('600002.SH', '乙单针', {{ zg_clean: true, zg: {{ ok: true, t1: ['单针'], t2: ['单针'] }} }})] }},
      {{ key: '五日线', name: '五日线', rows: [mkRow('600005.SH', '戊五日', {{ _ds: 82, _dg: 'A' }})] }},
    ],
  }},
}};
const api = createPrefsAndFilter(S);
// 默认态保持原样
assert.equal(api.isTop30Custom(), false);
assert.deepEqual(api.resolveTop30Meta().rows.map((r) => r.code), ['600001.SH', '600002.SH']);
// 剔除单针：去掉乙单针，并由 B1 Tier-2 补位丙补位，同时拦截高位X丁高位X
api.applyPrefs({{ top30Strats: ['B1'] }});
assert.equal(api.isTop30Custom(), true);
const noNeedle = api.resolveTop30Meta();
assert.deepEqual(noNeedle.rows.map((r) => r.code), ['600001.SH', '600003.SH']);
assert.equal(noNeedle.tier1, 1);
assert.equal(noNeedle.tier2, 1);
// 勾选扩展策略「五日线」：戊五日进入 Tier-1 且高分排最前
api.applyPrefs({{ top30Strats: ['B1', '五日线'] }});
const with5d = api.resolveTop30Meta();
assert.deepEqual(with5d.rows.map((r) => r.code), ['600005.SH', '600001.SH', '600003.SH']);
assert.equal(with5d.tier1, 2);
// 清空策略：如实为空
api.applyPrefs({{ top30Strats: [] }});
assert.deepEqual(api.resolveTop30Meta().rows, []);
console.log('TOP30_STRATS_OK');
"""
    proc = subprocess.run([node, "--input-type=module", "-e", script], cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
    assert proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")
    assert "TOP30_STRATS_OK" in (proc.stdout or "")
