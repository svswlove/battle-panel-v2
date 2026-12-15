# -*- coding: utf-8 -*-
"""回放态板块轨迹因果回填/合成 + `/api/p/sector/track` + 前端四象/网格/指数贡献真实渲染单测。

覆盖场景：
1. 生产历史轨迹被滚存剥离 `boards`（仅保留 `{ts, all}`，复现 2026-12-04 10:00 截图问题）：
   - 保留真实 1m 帧数与 `all` 曲线，严格因果回填 `boards`（`chg_e`/`chg_w`/`amv_pct`/`amt_share`/`contrib`）；
   - `amv_pct` 按比例对齐 `real_all`，确保相对份额与贡献正负均衡，真实价格涨幅 `chg_e`/`chg_w` 不失真；
   - 零未来泄露（篡改 14:30 K 线不影响 10:00；不读 `>= replay_date` 的 `amv_board.db` 基线）；
   - 只读不修改原始 `raw_panel_doc`。
2. 纯因果合成日（缺失日与仅录下午但在早盘回放）：
   - 09:30 开盘点仅取早盘首根 `<=09:35` bar 的开盘价且成交额归零（开盘停牌股不泄露未来开盘价）；
   - 盘中相邻点间隔恒 `<= 3min`（不触发 `caliber.gapBreak` 断线），午休 11:30->13:00 保留真实断口；
   - 盘前 `09:20` 不泄露当日盘中帧。
3. 端到端链路（`replay_amv` -> `sector/track.build_sector_track` -> Node 真实执行 `sector_quad.js` / `sector.js` / `evo_render.js`）：
   - 混合回填轨与纯合成轨均验证 `weights_date < replay_date`、`weights` 键与 `boards` 键 100% 对齐；
   - 四象图（等权/加权）、网格视图（等权/加权）、指数贡献演变（正向/负向/正负对比 × 指数贡献/AMV涨跌）全部出图且折线含连续 `L` 段，绝不报「数据不足 / 缺昨收权重」。
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import sqlite3
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from app.plugins.sector import track as sector_track
from app.plugins.sim import replay_amv

ROOT = Path(__file__).resolve().parents[4]
FE_DIR = ROOT / "app" / "plugins" / "intraday" / "frontend"
JSDOM_API = ROOT.parent.parent / "node_modules" / "jsdom" / "lib" / "api.js"

L2_CODES = [f"8811{i:02d}.TI" for i in range(1, 13)]


@dataclass
class _FakeSimCtx:
    mode: str = "replay"
    session_id: str = "sim_amv_test"
    as_of_date: str = "20261204"
    as_of_time: str = "10:00:00"
    daily_watermark: str = "20261203"
    reveal: bool = False


def _make_amv_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "amv_board.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE daily_total (date TEXT, total REAL);
        CREATE TABLE sector_daily (
            date TEXT, level TEXT, code TEXT, name TEXT,
            amv REAL, share REAL, rank INT, d1 REAL, d5 REAL, d20 REAL
        );
        CREATE TABLE stock_top (
            date TEXT, sector_code TEXT, stock_code TEXT, stock_name TEXT,
            amt REAL, contrib REAL, rank INT
        );
        CREATE TABLE stock_amv (date TEXT, stock TEXT, amv REAL);
        CREATE TABLE stock_state (stock TEXT, date TEXT, alive REAL, sh REAL);
    """)
    conn.executemany("INSERT INTO daily_total VALUES (?, ?)", [
        ("2026-12-02", 9600.0),
        ("2026-12-03", 10000.0),
        # 未来日与当日毒数据：严禁被 2026-12-04 回放基线读取
        ("2026-12-04", 999999.0),
        ("2026-12-07", 888888.0),
    ])
    sec_rows = []
    top_rows = []
    amv_rows = []
    state_rows = []
    total_w = sum(500.0 + i * 60.0 for i in range(len(L2_CODES)))
    for i, code in enumerate(L2_CODES):
        amv = 500.0 + i * 60.0
        share = amv / total_w
        name = f"板块{i + 1:02d}"
        sec_rows.append(("2026-12-03", "L2", code, name, amv, share, i + 1))
        # 当日/未来毒数据
        sec_rows.append(("2026-12-04", "L2", code, name, 99999.0, 0.99, 1))
        s1 = f"60{1000 + i * 2:04d}"
        s2 = f"30{1000 + i * 2 + 1:04d}"
        top_rows.append(("2026-12-03", code, s1, f"甲{i}", amv * 0.65, share * 0.65, 1))
        top_rows.append(("2026-12-03", code, s2, f"乙{i}", amv * 0.35, share * 0.35, 2))
        amv_rows.append(("2026-12-03", s1, amv * 0.65))
        amv_rows.append(("2026-12-03", s2, amv * 0.35))
        state_rows.append((s1, "2026-12-03", 100.0, 1000.0))
        state_rows.append((s2, "2026-12-03", 80.0, 800.0))
    # BK9999 必须被剔除
    sec_rows.append(("2026-12-03", "L2", "BK9999", "未覆盖", 100.0, 0.01, 99))

    conn.executemany("INSERT INTO sector_daily VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, 0)", sec_rows)
    conn.executemany("INSERT INTO stock_top VALUES (?, ?, ?, ?, ?, ?, ?)", top_rows)
    conn.executemany("INSERT INTO stock_amv VALUES (?, ?, ?)", amv_rows)
    conn.executemany("INSERT INTO stock_state VALUES (?, ?, ?, ?)", state_rows)
    conn.commit()
    conn.close()
    return db_path


class _RichFakeMD:
    """多板块 + 6 指数合成行情，支持篡改午盘 bar 验证零未来泄露。"""

    def __init__(self, db_path: Path, *, mutate_pm: bool = False, suspend_first_sector_s2: bool = False) -> None:
        self._db_path = db_path
        self._mutate_pm = mutate_pm
        self._suspend_first_sector_s2 = suspend_first_sector_s2
        self.ctx = self

    def db_read(self, name: str) -> sqlite3.Connection:
        assert name == "amv_board.db"
        return sqlite3.connect(f"file:{self._db_path}?mode=ro", uri=True)

    def get_intraday_bars(
        self,
        ts_code: str,
        d8: str,
        *,
        as_of_time: Any = None,
        freq: str = "auto",
        session_id: str = "default",
    ) -> dict[str, Any]:
        iso = f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"
        if ts_code in (*replay_amv.IDX_CODES_6, "880008.SH"):
            idx_off = 0.2 if ts_code.startswith("000") else 0.6
            pm_bump = 8.0 if self._mutate_pm else 0.4
            pts = [
                ("09:31", 1000.0 * (1 + (idx_off * 0.5) / 100.0), 1000.0 * (1 + (idx_off * 0.7) / 100.0)),
                ("09:35", 1000.0 * (1 + (idx_off * 0.7) / 100.0), 1000.0 * (1 + (idx_off * 1.0) / 100.0)),
                ("09:45", 1000.0 * (1 + (idx_off * 1.0) / 100.0), 1000.0 * (1 + (idx_off * 1.4) / 100.0)),
                ("10:00", 1000.0 * (1 + (idx_off * 1.4) / 100.0), 1000.0 * (1 + (idx_off * 1.8) / 100.0)),
                ("11:30", 1000.0 * (1 + (idx_off * 1.8) / 100.0), 1000.0 * (1 + (idx_off * 2.0) / 100.0)),
                ("13:05", 1000.0 * (1 + (idx_off * 2.0) / 100.0), 1000.0 * (1 + (idx_off * 2.0 + pm_bump) / 100.0)),
                ("14:30", 1000.0 * (1 + (idx_off * 2.0) / 100.0), 1000.0 * (1 + (idx_off * 2.5 + pm_bump) / 100.0)),
            ]
            return {
                "ts_code": ts_code,
                "trade_date": d8,
                "freq": "1m",
                "prev_close": 1000.0,
                "bars": [{"t": f"{iso} {hm}:00", "open": o, "close": c, "amount": 1e9} for hm, o, c in pts],
            }

        code6 = ts_code.split(".")[0]
        if not (len(code6) == 6 and code6.isdigit()):
            return {"ts_code": ts_code, "trade_date": d8, "freq": "none", "bars": []}
        seq = int(code6[2:]) - 1000
        sec_idx = seq // 2
        is_second = (seq % 2) == 1
        # 前半板块上涨、后半板块下跌，形成四象限与正负贡献分化
        sign = 1.0 if sec_idx < 6 else -1.0
        mag = 0.6 + (sec_idx % 6) * 0.55
        if is_second:
            mag *= 0.72  # 制造 chg_w != chg_e

        if self._suspend_first_sector_s2 and sec_idx == 0 and is_second:
            # 模拟早盘停牌至 10:00 才复牌：09:30 绝不能泄露 10:00 的开盘价 110.0！
            return {
                "ts_code": ts_code,
                "trade_date": d8,
                "freq": "5m",
                "prev_close": 100.0,
                "bars": [
                    {"t": f"{iso} 10:00:00", "open": 110.0, "close": 112.0, "amount": 5e8},
                ],
            }

        pm_delta = (9.5 if self._mutate_pm else 0.5) * sign
        slots = [
            ("09:35", 100.0 * (1 + sign * mag * 0.35 / 100.0), 100.0 * (1 + sign * mag * 0.6 / 100.0), 1.0e8),
            ("09:40", 100.0 * (1 + sign * mag * 0.6 / 100.0), 100.0 * (1 + sign * mag * 0.85 / 100.0), 1.2e8),
            ("09:45", 100.0 * (1 + sign * mag * 0.85 / 100.0), 100.0 * (1 + sign * mag * 1.05 / 100.0), 1.3e8),
            ("09:50", 100.0 * (1 + sign * mag * 1.05 / 100.0), 100.0 * (1 + sign * mag * 1.2 / 100.0), 1.4e8),
            ("09:55", 100.0 * (1 + sign * mag * 1.2 / 100.0), 100.0 * (1 + sign * mag * 1.4 / 100.0), 1.5e8),
            ("10:00", 100.0 * (1 + sign * mag * 1.4 / 100.0), 100.0 * (1 + sign * mag * 1.6 / 100.0), 1.8e8),
            ("11:30", 100.0 * (1 + sign * mag * 1.6 / 100.0), 100.0 * (1 + sign * mag * 1.8 / 100.0), 2.0e8),
            ("13:05", 100.0 * (1 + sign * mag * 1.8 / 100.0), 100.0 * (1 + (sign * mag * 1.8 + pm_delta) / 100.0), 2.2e8),
            ("14:30", 100.0 * (1 + (sign * mag * 1.8 + pm_delta) / 100.0), 100.0 * (1 + (sign * mag * 2.1 + pm_delta) / 100.0), 3.0e8),
        ]
        return {
            "ts_code": ts_code,
            "trade_date": d8,
            "freq": "5m",
            "prev_close": 100.0,
            "bars": [
                {"t": f"{iso} {hm}:00", "open": o, "close": c, "amount": amt}
                for hm, o, c, amt in slots
            ],
        }

    def get_daily_bars(self, ts_code: str, date8: str, limit: int = 3, adjust: str = "raw") -> list[dict[str, Any]]:
        return []


def _make_stripped_real_doc() -> dict[str, Any]:
    """模拟生产 `amv_live_sector_track.json`：历史日已被滚存剥离 `boards`，仅剩 `{ts, all}`。"""
    frames_1204 = []
    for mm in range(30, 60):
        # 故意把 real_all 设得明显高于合成均值（如 +2.4%），检验比例对齐不会把所有板块压成负超额
        frames_1204.append({"ts": f"2026-12-04 09:{mm:02d}:49", "all": round(1.5 + (mm - 30) * 0.03, 4)})
    frames_1204.append({"ts": "2026-12-04 14:30:10", "all": -2.5})
    return {
        "meta": {"document_type": "amv_live_sector_track", "source": "qmt:full-tick+v9(tick_feed)"},
        "dates": {
            "20261203": [{"ts": "2026-12-03 15:00:00", "all": -0.4}],
            "20261204": frames_1204,
            "20261205": [{"ts": "2026-12-05 09:35:00", "all": 9.9}],
        },
    }


def test_hydrated_stripped_real_track_preserves_timestamps_and_zero_future_leak(tmp_path: Path) -> None:
    """剥离 boards 的历史真实轨：保留 1m 帧与 all，因果回填 boards，比例对齐且零未来泄露。"""
    db_path = _make_amv_db(tmp_path)
    raw_doc = _make_stripped_real_doc()
    raw_snapshot = copy.deepcopy(raw_doc)

    replay_amv.clear_cache()
    md_a = _RichFakeMD(db_path, mutate_pm=False)
    md_b = _RichFakeMD(db_path, mutate_pm=True)

    sc_a = _FakeSimCtx(session_id="hyd_a", as_of_date="20261204", as_of_time="10:00:00")
    sc_b = _FakeSimCtx(session_id="hyd_b", as_of_date="20261204", as_of_time="10:00:00")
    doc_a = replay_amv.build_sector_track_doc(md_a, sc_a, raw_panel_doc=raw_doc)
    doc_b = replay_amv.build_sector_track_doc(md_b, sc_b, raw_panel_doc=raw_doc)

    # 原始文档不得被原地修改
    assert raw_doc == raw_snapshot
    assert doc_a is not None and doc_b is not None
    assert doc_a == doc_b, "篡改 14:30 午盘 K 线绝不能影响 10:00 回放输出"
    assert "20261205" not in doc_a["dates"]
    assert doc_a["meta"]["synthesized"] is True
    assert doc_a["meta"]["boards_synthesized"] is True
    assert doc_a["meta"]["source"] == "sim:replay_amv_hybrid"

    frames = doc_a["dates"]["20261204"]
    assert len(frames) == 30, "应精确保留 09:30:49..09:59:49 共 30 个真实 1m 帧，过滤掉 14:30:10"
    assert frames[0]["ts"] == "2026-12-04 09:30:49"
    assert frames[-1]["ts"] == "2026-12-04 09:59:49"
    assert frames[-1]["all"] == pytest.approx(1.5 + 29 * 0.03, abs=1e-4)

    # 每一帧（含 09:30:49 首帧）都必须带有全部 12 个 L2 板块与完整字段
    for fr in frames:
        boards = fr.get("boards") or {}
        assert set(boards) == set(L2_CODES)
        for code, b in boards.items():
            for key in ("name", "amv_pct", "change_pct", "chg_e", "chg_w", "amt_share", "contrib"):
                assert b.get(key) is not None, (fr["ts"], code, key)

    # 09:59:49 严禁偷看 10:00:00 合成帧（应使用 <=09:59:49 的 09:55:00 帧）
    last_boards = frames[-1]["boards"]
    # 09:55 时 881101.TI（sec_idx=0, mag=0.6）: s1=+0.84%, s2=+0.6048%, chg_e=0.7224%（绝非 10:00 的 +0.96%/+0.6912%）
    assert last_boards["881101.TI"]["chg_e"] == pytest.approx(0.7224, abs=1e-2)
    assert last_boards["881101.TI"]["chg_w"] != last_boards["881101.TI"]["chg_e"]
    # amv_pct 已按比例对齐 real_all，故存在正超额与负超额两派板块
    real_all = frames[-1]["all"]
    pos_rel = [c for c, b in last_boards.items() if b["amv_pct"] > real_all]
    neg_rel = [c for c, b in last_boards.items() if b["amv_pct"] < real_all]
    assert len(pos_rel) >= 4 and len(neg_rel) >= 4, (len(pos_rel), len(neg_rel))

    replay_amv.clear_cache("hyd_a")
    replay_amv.clear_cache("hyd_b")


def test_pure_synth_cadence_within_3m_and_0930_causal_open(tmp_path: Path) -> None:
    """纯合成日与早盘缺失真实帧场景：步长 <=3m 不触发断线，09:30 开盘点严格因果不泄露停牌股。"""
    db_path = _make_amv_db(tmp_path)
    replay_amv.clear_cache()
    md = _RichFakeMD(db_path, suspend_first_sector_s2=True)

    # 1. 盘前 09:20：不泄露当日盘中帧
    pre_doc = replay_amv.build_sector_track_doc(
        md,
        _FakeSimCtx(session_id="cad_test", as_of_date="20261204", as_of_time="09:20:00"),
        raw_panel_doc={"dates": {}},
    )
    assert pre_doc is None

    # 2. 下午才有真实记录的日期在早盘 10:00 回放：必须回落到纯因果合成而非返回空列表
    pm_only_raw = {"dates": {"20261204": [{"ts": "2026-12-04 13:48:47", "all": 1.1}]}}
    am_doc = replay_amv.build_sector_track_doc(
        md,
        _FakeSimCtx(session_id="cad_test", as_of_date="20261204", as_of_time="10:00:00"),
        raw_panel_doc=pm_only_raw,
    )
    assert am_doc is not None and am_doc["meta"]["source"] == "sim:replay_amv_synth"
    am_frames = am_doc["dates"]["20261204"]
    assert am_frames[0]["ts"] == "2026-12-04 09:30:00"
    assert am_frames[-1]["ts"] == "2026-12-04 10:00:00"
    # 09:30 开盘点：881101.TI 的 s2 停牌至 10:00，故 09:30 仅含 s1 开盘涨幅 +0.21%，绝不泄露 s2 的 +10%
    b0930 = am_frames[0]["boards"]["881101.TI"]
    assert b0930["chg_e"] == pytest.approx(0.21, abs=1e-2)
    assert b0930["chg_e"] < 2.0

    # 3. 全天帧间隔校验：上午/下午内部相邻间隔恒 <=3 分钟，午休保留 90 分钟断口
    full_doc = replay_amv.build_sector_track_doc(
        md,
        _FakeSimCtx(session_id="cad_test", as_of_date="20261204", as_of_time="15:00:00"),
        raw_panel_doc={"dates": {}},
    )
    assert full_doc is not None
    full_frames = full_doc["dates"]["20261204"]
    ts_objs = [dt.datetime.strptime(f["ts"], "%Y-%m-%d %H:%M:%S") for f in full_frames]
    saw_lunch_gap = False
    for a, b in zip(ts_objs, ts_objs[1:]):
        diff_min = (b - a).total_seconds() / 60.0
        if a.strftime("%H:%M") == "11:30" and b.strftime("%H:%M") == "13:00":
            assert diff_min == 90.0
            saw_lunch_gap = True
        else:
            assert 0 < diff_min <= 3.0, f"异常步长 {a} -> {b} ({diff_min}m)"
    assert saw_lunch_gap is True

    replay_amv.clear_cache("cad_test")


def test_replay_sector_track_end_to_end_frontend_rendering(tmp_path: Path) -> None:
    """端到端验收：回放态 `/api/p/sector/track` 产出在 Node 真实前端四象/网格/指数贡献全部成图。"""
    if not JSDOM_API.is_file():
        pytest.skip("jsdom unavailable")
    db_path = _make_amv_db(tmp_path)
    replay_amv.clear_cache()
    md = _RichFakeMD(db_path)
    sc = _FakeSimCtx(session_id="e2e_render", as_of_date="20261204", as_of_time="10:00:00")

    class _SectorReplayCtx:
        def __init__(self, track_doc: dict[str, Any]) -> None:
            self._doc = track_doc

            class _Sim:
                @staticmethod
                def is_replay() -> bool:
                    return True

                @staticmethod
                def effective_now() -> dt.datetime:
                    return dt.datetime(2026, 12, 4, 10, 0, 0)

            self.sim = _Sim()

        def panel_json(self, name: str) -> dict[str, Any]:
            assert name == "amv_live_sector_track"
            return self._doc

        def db_read(self, name: str) -> sqlite3.Connection:
            assert name == "amv_board.db"
            return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)

    # 同时验证 2 种路径：A) 历史剥离 boards 混合回填轨；B) 全量因果纯合成轨
    hybrid_doc = replay_amv.build_sector_track_doc(md, sc, raw_panel_doc=_make_stripped_real_doc())
    synth_doc = replay_amv.build_sector_track_doc(md, sc, raw_panel_doc={"dates": {}})
    assert hybrid_doc is not None and synth_doc is not None

    for mode_name, doc in (("hybrid", hybrid_doc), ("synth", synth_doc)):
        resp = sector_track.build_sector_track(_SectorReplayCtx(doc), "")
        assert resp["date"] == "20261204"
        assert resp["weights_date"] == "2026-12-03", f"{mode_name}: 权重必须严格取 < replay_date 的上一交易日"
        assert resp["stale"] is False
        assert "BK9999" not in resp["weights"]
        assert set(resp["weights"]) == set(L2_CODES)
        assert set(resp["boards"]) == set(L2_CODES)
        assert all(w > 0 for w in resp["weights"].values())

        script = f"""
const {{ JSDOM }} = await import({json.dumps(JSDOM_API.as_uri())});
const dom = new JSDOM('<!doctype html><html><body><div id="host"></div></body></html>', {{ url: 'http://127.0.0.1:8810/' }});
globalThis.window = dom.window;
globalThis.document = dom.window.document;
globalThis.AbortController = dom.window.AbortController || AbortController;

const Q = await import({json.dumps((FE_DIR / 'sector_quad.js').as_uri())});
const S = await import({json.dumps((FE_DIR / 'sector.js').as_uri())});
const E = await import({json.dumps((FE_DIR / 'evo_render.js').as_uri())});

const track = {json.dumps(resp)};
const cfg = {{
  EVO_PAL: ['#1','#2','#3','#4','#5','#6','#7','#8','#9','#0'],
  EVO_IDX_PAL: ['#a','#b','#c','#d','#e','#f'],
  EVO_CHART_H: 330,
}};

const qE = Q.quadHtml({{ uid: 'qe', track, chg: 'e', cal: 'rel', pins: [], celestials: null }});
const qW = Q.quadHtml({{ uid: 'qw', track, chg: 'w', cal: 'rel', pins: [], celestials: null }});

const host = document.getElementById('host');
const stG = S.createState(host, host, {{}});
stG.track = track; stG.view = 'grid';
stG.chg = 'e'; S.paint(stG);
const gE = host.innerHTML;
stG.chg = 'w'; S.paint(stG);
const gW = host.innerHTML;

const evo = {{}};
for (const dir of ['pos', 'neg', 'all']) {{
  for (const srt of ['contrib', 'amv']) {{
    const stE = {{ mode: 'amv', dir, srt, sel: null, idxOn: {{}}, win: null, bfState: '', hooks: {{ track: () => track }} }};
    const h = E.buildEvoHtml(stE, cfg);
    const lines = [...h.matchAll(/class="evo-line"[^>]*d="([^"]*)"/g)].map(m => m[1]);
    const ranks = (h.match(/class="evo-rank-row/g) || []).length;
    evo[dir + '_' + srt] = {{
      noMissingWeight: !h.includes('缺昨收权重'),
      hasBaseDate: h.includes('基准 12-03'),
      lineCount: lines.length,
      allContinuous: lines.length > 0 && lines.every(d => d.includes('L')),
      ranks,
    }};
  }}
}}

const amvSvg = E.amvChart({{ mode: 'amv', dir: 'pos', srt: 'contrib', sel: null, idxOn: {{}}, win: null, bfState: '', hooks: {{ track: () => track }} }}, 330, cfg);
const amvPaths = [...amvSvg.matchAll(/<path d="([^"]*)"/g)].map(m => m[1]);

console.log(JSON.stringify({{
  quadE_ok: qE.includes('<svg class="st-quad"') && !qE.includes('数据不足') && (qE.match(/class="st-bub/g) || []).length >= 12,
  quadW_ok: qW.includes('<svg class="st-quad"') && !qW.includes('数据不足') && (qW.match(/class="st-bub/g) || []).length >= 12,
  gridE_ok: gE.includes('st-grids') && !gE.includes('无数据') && gE.includes(' L'),
  gridW_ok: gW.includes('st-grids') && !gW.includes('无数据') && gW.includes(' L'),
  amvContinuous: amvPaths.some(d => d.includes('L')),
  evo,
}}));
"""
        with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as fh:
            fh.write(script)
            tmp = fh.name
        try:
            proc = subprocess.run(["node", tmp], capture_output=True, text=True, timeout=45)
            assert proc.returncode == 0, f"{mode_name} node failed:\n{proc.stderr}"
            out = json.loads(proc.stdout.strip().splitlines()[-1])
        finally:
            Path(tmp).unlink(missing_ok=True)

        assert out["quadE_ok"] is True, (mode_name, out)
        assert out["quadW_ok"] is True, (mode_name, out)
        assert out["gridE_ok"] is True, (mode_name, out)
        assert out["gridW_ok"] is True, (mode_name, out)
        assert out["amvContinuous"] is True, (mode_name, out)
        for combo, res in out["evo"].items():
            assert res["noMissingWeight"] is True, (mode_name, combo, res)
            assert res["hasBaseDate"] is True, (mode_name, combo, res)
            assert res["lineCount"] == 10, (mode_name, combo, res)
            assert res["allContinuous"] is True, (mode_name, combo, res)
            assert res["ranks"] == 10, (mode_name, combo, res)

    replay_amv.clear_cache("e2e_render")
