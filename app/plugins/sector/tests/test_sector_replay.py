# -*- coding: utf-8 -*-
"""sector 前端 onSimClockChange 静默刷新（不闪 is-loading，换日清缓存）单测。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
JSDOM_API = ROOT.parent.parent / "node_modules" / "jsdom" / "lib" / "api.js"


def test_sector_on_sim_clock_change_silent_flow_and_day_reload() -> None:
    if not JSDOM_API.is_file():
        pytest.skip("jsdom unavailable")
    fe_url = (ROOT / "app" / "plugins" / "sector" / "frontend.js").as_uri()
    jsdom_url = JSDOM_API.as_uri()
    script = f"""
const {{ JSDOM }} = await import({json.dumps(jsdom_url)});
const dom = new JSDOM('<!doctype html><html><head></head><body><div id="host"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.localStorage = dom.window.localStorage;
globalThis.CustomEvent = dom.window.CustomEvent;
globalThis.HTMLElement = dom.window.HTMLElement;
globalThis.getComputedStyle = dom.window.getComputedStyle;

const calls = [];
const api = {{
  async get(p) {{
    calls.push(p);
    if (p === '/catalog') return {{ l2: [{{ code: '881101.TI', name: '种植业', level: 'L2', l1: '农林牧渔' }}], l3: [], concept: [], index: [] }};
    if (p === '/mainline') return {{ ok: true, items: [], active: [] }};
    if (p.startsWith('/rank_recent')) return {{ dates: ['2026-12-10', '2026-12-11'], codes: ['881101.TI'], share: [[1.0], [1.2]], amv: [[10], [12]], ma10: [[9], [10]], pct: [[0.5], [1.1]] }};
    if (p.startsWith('/board_flow')) return {{ flow_calc: {{ '881101.TI': 1.2 }}, real_pct: {{ '881101.TI': 1.5 }}, real_pct_live: true, real_pct_date: '2026-12-11', live_phase: 'intraday' }};
    return {{}};
  }},
}};

const mod = await import({json.dumps(fe_url)});
const card = mod.default.cards[0];
const host = document.getElementById('host');
await card.mount(host, {{ api }});
let sawLoading = false;
const origAdd = card.body.classList.add.bind(card.body.classList);
card.body.classList.add = (...cls) => {{ if (cls.includes('is-loading')) sawLoading = true; return origAdd(...cls); }};

const n0 = calls.length;
await card.onSimClockChange({{ dateChanged: false, revealChanged: false }});
const sameDayCalls = calls.slice(n0);

const n1 = calls.length;
await card.onSimClockChange({{ dateChanged: true, revealChanged: false }});
const dayCalls = calls.slice(n1);

await card.unmount();
console.log(JSON.stringify({{
  sawLoading,
  sameDayHasFlow: sameDayCalls.some((c) => c.startsWith('/board_flow')),
  sameDayNoRankRecent: !sameDayCalls.some((c) => c.startsWith('/rank_recent')),
  dayHasRankRecent: dayCalls.some((c) => c.startsWith('/rank_recent')),
  dayHasMainline: dayCalls.includes('/mainline'),
}}));
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["sawLoading"] is False, "回放刷新绝不得添加 is-loading 闪烁"
    assert out["sameDayHasFlow"] is True
    assert out["sameDayNoRankRecent"] is True
    assert out["dayHasRankRecent"] is True
    assert out["dayHasMainline"] is True


def test_sector_track_replay_strict_t1_weights_and_skeleton_clamp(tmp_path: Path) -> None:
    """回放态 `build_sector_track` 权重严格 `< replay_date`（含缺轨骨架与未来 `?date=` 拦截），并兜底末帧非空 boards。"""
    import datetime as dt
    import sqlite3
    from app.plugins.sector import track as sector_track

    db_path = tmp_path / "amv_board.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE sector_daily (date TEXT, level TEXT, code TEXT, name TEXT, amv REAL, share REAL, rank INT)")
    conn.executemany("INSERT INTO sector_daily VALUES (?, ?, ?, ?, ?, ?, ?)", [
        ("2026-12-03", "L2", "881101.TI", "种植业与林业", 100.0, 0.0045, 1),
        ("2026-12-03", "L2", "881102.TI", "养殖业", 80.0, 0.0036, 2),
        ("2026-12-03", "L2", "BK9999", "未覆盖", 10.0, 0.001, 99),
        # 当日与未来日毒数据：在 2026-12-04 回放态严禁泄露
        ("2026-12-04", "L2", "881101.TI", "种植业与林业", 999.0, 0.99, 1),
        ("2026-12-07", "L2", "881101.TI", "种植业与林业", 999.0, 0.88, 1),
    ])
    conn.commit()
    conn.close()

    class _ReplayCtx:
        def __init__(self, doc: dict | None) -> None:
            self._doc = doc

            class _Sim:
                @staticmethod
                def is_replay() -> bool:
                    return True

                @staticmethod
                def effective_now() -> dt.datetime:
                    return dt.datetime(2026, 12, 4, 10, 0, 0)

            self.sim = _Sim()

        def panel_json(self, name: str):
            if self._doc is None:
                raise FileNotFoundError(name)
            return self._doc

        def db_read(self, name: str):
            assert name == "amv_board.db"
            return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)

    # 1. 无轨迹骨架 + 传入未来日期 `?date=20261208` -> 仍强制夹到回放日，返回严格 T-1 权重（2026-12-03）
    sk = sector_track.build_sector_track(_ReplayCtx(None), "20261208")
    assert sk["sim_sealed"] is True
    assert sk["date"] == "20261204"
    assert sk["weights_date"] == "2026-12-03"
    assert sk["weights"] == {"881101.TI": 0.45, "881102.TI": 0.36}

    # 2. 有混合回填轨迹：末帧 boards 缺失时回退最近非空 boards；boards_synthesized 不误报 stale
    doc = {
        "meta": {"replay": True, "synthesized": True, "boards_synthesized": True},
        "dates": {
            "20261204": [
                {
                    "ts": "2026-12-04 09:50:00",
                    "all": 1.2,
                    "boards": {
                        "881101.TI": {"name": "种植业与林业", "amv_pct": 1.8, "chg_e": 1.1, "chg_w": 1.3, "amt_share": 0.5},
                    },
                },
                {"ts": "2026-12-04 09:51:00", "all": 1.25, "boards": {}},
            ],
        },
    }
    res = sector_track.build_sector_track(_ReplayCtx(doc), "20261215")
    assert res["date"] == "20261204"
    assert res["weights_date"] == "2026-12-03"
    assert res["weights"] == {"881101.TI": 0.45, "881102.TI": 0.36}
    assert "881101.TI" in res["boards"]
    assert res["stale"] is False

