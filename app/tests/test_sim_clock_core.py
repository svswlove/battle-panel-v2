# -*- coding: utf-8 -*-
"""Core 0.4.0 可插拔时光机底座与只读 Parquet 白名单契约测试。

覆盖：
  1. `paths.READABLE_PARQUET_DIR` / `paths.parquet_dir()` / `paths.PANEL_HISTORY_DIR`
  2. `manifest` `CORE_VERSION == "0.4.0"` + `data.parquet` 校验与 `public()["data"]["parquet"]`
  3. `SimContext` / `sim_clock` 门面 + `contract` 转口 + `ctx.sim`
  4. SQLite `TEMP VIEW` 时间帷幕（5 个只读库实测表/列名格式 + mini-db 缺失表容错 + 只读保持）
  5. `ctx.panel_json` Fail-Closed + `sim.panel_json` 钩子放行
  6. 写闸门（7 个写/动作入口 + `panel_lock`）与 `sim.write_sandbox` 重定向
  7. `cache_read` / `cache_write` 回放态彻底隔离防污染
  8. `trade_clock` 回放态透明读 `sim_clock.effective_now()`
  9. `quotes` / `live_quotes` / `amvlive` 回放态物理断流 + 钩子委派
 10. `main.py::_sim_clock_middleware` 端到端：无钩子 100% 退回实盘、`/api/p/sim/` 豁免、
     控制面 5 端点 409 硬拦截、请求结束 `finally` 复位上下文。
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import amvlive, contract, live_quotes, paths, quotes, sim_clock, trade_clock  # noqa: E402
from app.core.contract import (  # noqa: E402
    CORE_VERSION,
    ContractError,
    PluginContext,
    SimContext,
    get_sim_context,
    is_replay,
    register_hook,
    validate_manifest,
    version_cmp,
)
from app.core.main import create_app  # noqa: E402


# ---------------------------------------------------------------- 公共夹具与辅助


class _FakeCal:
    """确定性交易日历：2026-12-01..04（周二~周五）为交易日，12-05/06 为周末。"""

    def __init__(self, days: list[str] | None = None) -> None:
        raw = days or ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]
        self.days = {dt.date.fromisoformat(d) for d in raw}

    def is_trading_day(self, d: dt.date) -> bool:
        return d in self.days

    def get_trading_dates(self, start: str, end: str) -> list[str]:
        s = dt.date.fromisoformat(str(start)[:10])
        e = dt.date.fromisoformat(str(end)[:10])
        return [d.isoformat() for d in sorted(self.days) if s <= d <= e]


@pytest.fixture()
def fake_cal(monkeypatch: pytest.MonkeyPatch) -> _FakeCal:
    cal = _FakeCal()
    monkeypatch.setattr(trade_clock, "_CAL", {"tried": True, "mod": cal, "error": None})
    monkeypatch.setattr(trade_clock, "_DEGRADED", {"active": False, "reason": None})
    return cal


@pytest.fixture(autouse=True)
def _clean_hooks_and_sim(monkeypatch: pytest.MonkeyPatch):
    """每条用例前后隔离 `sim.*` 钩子与 ContextVar，保证零污染。

    `from app.core.main import create_app` 会在 import 期载入真实插件并预注册 `sim.*` 钩子；
    用例执行前需先清掉已有 `sim.*` 钩子以测纯无钩子态，退出后原样还原 `saved_hooks`。
    """
    saved_hooks = dict(contract._HOOKS)
    for key in [k for k in contract._HOOKS if k.startswith("sim.")]:
        contract._HOOKS.pop(key, None)
    tok = sim_clock.set_sim_context(sim_clock.LIVE_CONTEXT)
    try:
        yield
    finally:
        sim_clock.reset_sim_context(tok)
        contract._HOOKS.clear()
        contract._HOOKS.update(saved_hooks)


def _manifest_dict(
    pid: str = "demo",
    *,
    data_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data_block: dict[str, Any] = {"read": [], "panel": [], "write": []}
    if data_extra:
        data_block.update(data_extra)
    return {
        "manifest_version": 1,
        "id": pid,
        "name": f"插件 {pid}",
        "version": "0.1.0",
        "min_core_version": "0.4.0",
        "enabled": True,
        "kind": "domain",
        "backend": {"module": "backend", "entry": "register", "timeout_ms": 5000, "permissions": []},
        "frontend": {"module": "frontend.js", "cards": []},
        "data": data_block,
        "config": {},
        "depends": [],
    }


def _make_ctx(
    tmp_path: Path,
    pid: str = "demo",
    *,
    data_extra: dict[str, Any] | None = None,
) -> PluginContext:
    pdir = tmp_path / pid
    pdir.mkdir(parents=True, exist_ok=True)
    m = validate_manifest(_manifest_dict(pid, data_extra=data_extra), pdir)
    return PluginContext(m)


# ---------------------------------------------------------------- 1. paths & manifest & parquet_dir


def test_paths_parquet_and_panel_history_constants() -> None:
    assert version_cmp(CORE_VERSION, "0.4.0") >= 0
    assert set(paths.READABLE_PARQUET_DIR) == {"tdx_5m", "tdx_1m"}
    assert paths.parquet_dir("tdx_5m") == paths.DATA_DIR / "cache" / "tdx_5m"
    assert paths.parquet_dir("tdx_1m") == paths.DATA_DIR / "cache" / "tdx_1m"
    assert paths.parquet_dir("not_allowed") is None
    assert paths.PANEL_HISTORY_DIR == paths.OUT_DIR / "panel_history"


def test_manifest_parquet_validation_and_public(tmp_path: Path) -> None:
    pdir = tmp_path / "sim_probe"
    pdir.mkdir()
    m = validate_manifest(
        _manifest_dict("sim_probe", data_extra={"parquet": ["tdx_5m", "tdx_1m"]}),
        pdir,
    )
    assert m.parquet_read == ("tdx_5m", "tdx_1m")
    assert m.public()["data"]["parquet"] == ["tdx_5m", "tdx_1m"]

    with pytest.raises(ContractError, match="data.parquet"):
        validate_manifest(
            _manifest_dict("sim_probe", data_extra={"parquet": ["evil_parquet"]}),
            pdir,
        )

    with pytest.raises(ContractError, match="只能包含字符串"):
        validate_manifest(
            _manifest_dict("sim_probe", data_extra={"parquet": [123]}),
            pdir,
        )


def test_ctx_parquet_dir_checks_manifest_whitelist_and_existence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    d5 = tmp_path / "tdx_5m"
    d5.mkdir()
    monkeypatch.setattr(
        paths,
        "READABLE_PARQUET_DIR",
        {"tdx_5m": d5, "tdx_1m": tmp_path / "missing_1m"},
    )
    ctx_ok = _make_ctx(tmp_path, "p_ok", data_extra={"parquet": ["tdx_5m", "tdx_1m"]})
    assert ctx_ok.parquet_dir("tdx_5m") == d5
    with pytest.raises(FileNotFoundError):
        ctx_ok.parquet_dir("tdx_1m")

    ctx_no = _make_ctx(tmp_path, "p_no", data_extra={"parquet": []})
    with pytest.raises(PermissionError):
        ctx_no.parquet_dir("tdx_5m")

    rogue = PluginContext(dataclasses.replace(ctx_ok.manifest, parquet_read=("evil",)))
    with pytest.raises(PermissionError):
        rogue.parquet_dir("evil")


# ---------------------------------------------------------------- 2. SimContext & sim_clock 门面


def test_sim_clock_live_defaults_and_contract_reexports(tmp_path: Path) -> None:
    assert get_sim_context() == sim_clock.LIVE_CONTEXT
    assert is_replay() is False
    assert sim_clock.daily_watermark() == ""
    assert sim_clock.stream_ts() == 0
    assert sim_clock.cache_scope() == "live"
    assert sim_clock.is_revealed() is True

    ctx = _make_ctx(tmp_path, "demo")
    assert ctx.sim is sim_clock
    assert ctx.sim.is_replay() is False


def test_sim_context_watermarks_and_contextvar_lifecycle(fake_cal: _FakeCal) -> None:
    # 盘中 10:30 (< 15:00) -> daily_watermark 为上一交易日 20261202
    c_mid = SimContext(
        mode="replay",
        session_id="sess1",
        as_of_date="2026-12-03",
        as_of_time="10:30",
        reveal=False,
        blind=True,
    )
    assert c_mid.as_of_date == "20261203"
    assert c_mid.as_of_time == "10:30:00"
    assert c_mid.daily_watermark == "20261202"
    expected_ts = int(dt.datetime(2026, 12, 3, 10, 30, 0, tzinfo=sim_clock.TZ_SHANGHAI).timestamp())
    assert c_mid.stream_ts == expected_ts

    # 收盘 15:00 (>= 15:00) -> daily_watermark 推进到当日 20261203
    c_close = SimContext(
        mode="replay",
        session_id="sess1",
        as_of_date="20261203",
        as_of_time="15:00:00",
        reveal=True,
    )
    assert c_close.daily_watermark == "20261203"

    tok = sim_clock.set_sim_context(c_mid)
    try:
        assert is_replay() is True
        assert sim_clock.effective_now() == dt.datetime(2026, 12, 3, 10, 30, 0)
        assert sim_clock.daily_watermark() == "20261202"
        assert sim_clock.stream_ts() == expected_ts
        assert sim_clock.is_revealed() is False
        assert "sess1" in sim_clock.cache_scope()
        assert sim_clock.cache_scope("daily") == "replay:d:20261202:r0"
    finally:
        sim_clock.reset_sim_context(tok)

    assert is_replay() is False
    assert sim_clock.is_revealed() is True


# ---------------------------------------------------------------- 3. SQLite TEMP VIEW 时间帷幕


def _build_test_dbs(data_dir: Path) -> dict[str, Path]:
    data_dir.mkdir(parents=True, exist_ok=True)
    dbs: dict[str, Path] = {}

    # 1. track_pool.db（含真实列格式：kline/factor/sentiment/signal=TEXT YYYYMMDD，corp_action.event_date=INTEGER YYYYMMDD）
    tp = data_dir / "track_pool.db"
    c = sqlite3.connect(tp)
    c.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, close REAL)")
    c.executemany(
        "INSERT INTO kline VALUES (?, ?, ?)",
        [("000001.SZ", "20261202", 10.0), ("000001.SZ", "20261203", 11.0), ("000001.SZ", "20261204", 12.0)],
    )
    c.execute("CREATE TABLE factor (ts_code TEXT, trade_date TEXT, qfq_scale REAL)")
    c.executemany(
        "INSERT INTO factor VALUES (?, ?, ?)",
        [("000001.SZ", "20261202", 1.0), ("000001.SZ", "20261204", 1.2)],
    )
    c.execute("CREATE TABLE corp_action (ts_code TEXT, event_date INTEGER, m REAL)")
    c.executemany(
        "INSERT INTO corp_action VALUES (?, ?, ?)",
        [("000001.SZ", 20261202, 1.0), ("000001.SZ", 20261203, 1.1)],
    )
    c.execute("CREATE TABLE sentiment (trade_date TEXT, zt_total REAL)")
    c.executemany("INSERT INTO sentiment VALUES (?, ?)", [("20261202", 50.0), ("20261203", 99.0)])
    c.execute("CREATE TABLE signal (ts_code TEXT, trade_date TEXT, signal_type TEXT)")
    c.executemany(
        "INSERT INTO signal VALUES (?, ?, ?)",
        [("000001.SZ", "20261202", "B1"), ("000001.SZ", "20261203", "B1")],
    )
    c.commit()
    c.close()
    dbs["track_pool.db"] = tp

    # 2. amv_board.db（全部 7 表均为 date TEXT YYYY-MM-DD）
    ab = data_dir / "amv_board.db"
    c = sqlite3.connect(ab)
    for tbl in ("daily_total", "sector_daily", "board_flow", "stock_amv", "stock_top", "stock_flow", "stock_state"):
        c.execute(f"CREATE TABLE {tbl} (date TEXT, v REAL)")
        c.executemany(
            f"INSERT INTO {tbl} VALUES (?, ?)",
            [("2026-12-02", 1.0), ("2026-12-03", 2.0), ("2026-12-04", 3.0)],
        )
    c.commit()
    c.close()
    dbs["amv_board.db"] = ab

    # 3. ths_index.db（index_daily.date TEXT YYYYMMDD）
    ti = data_dir / "ths_index.db"
    c = sqlite3.connect(ti)
    c.execute("CREATE TABLE index_daily (date TEXT, code TEXT, c REAL)")
    c.executemany(
        "INSERT INTO index_daily VALUES (?, ?, ?)",
        [("20261202", "881101.TI", 100.0), ("20261203", "881101.TI", 105.0)],
    )
    c.commit()
    c.close()
    dbs["ths_index.db"] = ti

    # 4. news.db（news_raw.source_ts INTEGER, news_group.first_source_ts INTEGER）
    nd = data_dir / "news.db"
    ts_before = int(dt.datetime(2026, 12, 3, 10, 0, 0, tzinfo=sim_clock.TZ_SHANGHAI).timestamp())
    ts_exact = int(dt.datetime(2026, 12, 3, 10, 30, 0, tzinfo=sim_clock.TZ_SHANGHAI).timestamp())
    ts_after = int(dt.datetime(2026, 12, 3, 10, 31, 0, tzinfo=sim_clock.TZ_SHANGHAI).timestamp())
    c = sqlite3.connect(nd)
    c.execute("CREATE TABLE news_raw (uid TEXT, source_ts INTEGER, title TEXT)")
    c.executemany(
        "INSERT INTO news_raw VALUES (?, ?, ?)",
        [("n1", ts_before, "past"), ("n2", ts_exact, "now"), ("n3", ts_after, "future")],
    )
    c.execute("CREATE TABLE news_group (group_id INTEGER, first_source_ts INTEGER)")
    c.executemany("INSERT INTO news_group VALUES (?, ?)", [(1, ts_before), (2, ts_after)])
    c.commit()
    c.close()
    dbs["news.db"] = nd

    # 5. buy_signal.db（单日覆写表：回放态全屏蔽为空视图）
    bs = data_dir / "buy_signal.db"
    c = sqlite3.connect(bs)
    c.execute("CREATE TABLE stock_signal (stock TEXT, daily_date TEXT)")
    c.execute("INSERT INTO stock_signal VALUES ('000001.SZ', '20261204')")
    c.execute("CREATE TABLE etf_signal (etf TEXT, daily_date TEXT)")
    c.execute("INSERT INTO etf_signal VALUES ('510300.SH', '20261204')")
    c.commit()
    c.close()
    dbs["buy_signal.db"] = bs

    return dbs


def test_sqlite_time_veil_across_all_five_dbs_and_readonly_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_cal: _FakeCal
) -> None:
    dbs = _build_test_dbs(tmp_path / "dbs")
    monkeypatch.setattr(paths, "READABLE_DB", dbs)
    ctx = _make_ctx(tmp_path, "reader", data_extra={"read": list(dbs)})

    # 实盘态：所有未来行都可见
    conn_live = ctx.db_read("track_pool.db")
    try:
        assert [r["trade_date"] for r in conn_live.execute("SELECT trade_date FROM kline").fetchall()] == [
            "20261202", "20261203", "20261204"
        ]
    finally:
        conn_live.close()

    # 回放态：2026-12-03 10:30 -> W_daily=20261202（15:00前不泄露当日收盘！），stream_ts=10:30:00
    sim_ctx = SimContext(mode="replay", session_id="s1", as_of_date="20261203", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sim_ctx):
        # track_pool.db
        c_tp = ctx.db_read("track_pool.db")
        try:
            assert [r["trade_date"] for r in c_tp.execute("SELECT trade_date FROM kline").fetchall()] == ["20261202"]
            assert [r["trade_date"] for r in c_tp.execute("SELECT trade_date FROM factor").fetchall()] == ["20261202"]
            assert [r["event_date"] for r in c_tp.execute("SELECT event_date FROM corp_action").fetchall()] == [20261202]
            assert [r["trade_date"] for r in c_tp.execute("SELECT trade_date FROM sentiment").fetchall()] == ["20261202"]
            assert [r["trade_date"] for r in c_tp.execute("SELECT trade_date FROM signal").fetchall()] == ["20261202"]
            # 只读锁必须依然生效
            with pytest.raises(sqlite3.OperationalError):
                c_tp.execute("INSERT INTO main.kline VALUES ('000002.SZ', '20261201', 5.0)")
        finally:
            c_tp.close()

        # amv_board.db（YYYY-MM-DD 精确匹配）
        c_ab = ctx.db_read("amv_board.db")
        try:
            for tbl in ("daily_total", "sector_daily", "board_flow", "stock_amv", "stock_top", "stock_flow", "stock_state"):
                rows = [r["date"] for r in c_ab.execute(f"SELECT date FROM {tbl}").fetchall()]
                assert rows == ["2026-12-02"], f"{tbl} 漏滤: {rows}"
        finally:
            c_ab.close()

        # ths_index.db（YYYYMMDD 精确匹配）
        c_ti = ctx.db_read("ths_index.db")
        try:
            assert [r["date"] for r in c_ti.execute("SELECT date FROM index_daily").fetchall()] == ["20261202"]
        finally:
            c_ti.close()

        # news.db（按 stream_ts 精确截断到 10:30:00）
        c_nd = ctx.db_read("news.db")
        try:
            assert [r["uid"] for r in c_nd.execute("SELECT uid FROM news_raw ORDER BY source_ts").fetchall()] == [
                "n1", "n2"
            ]
            assert [r["group_id"] for r in c_nd.execute("SELECT group_id FROM news_group").fetchall()] == [1]
        finally:
            c_nd.close()

        # buy_signal.db（全屏蔽为空视图）
        c_bs = ctx.db_read("buy_signal.db")
        try:
            assert c_bs.execute("SELECT COUNT(*) FROM stock_signal").fetchone()[0] == 0
            assert c_bs.execute("SELECT COUNT(*) FROM etf_signal").fetchone()[0] == 0
        finally:
            c_bs.close()


def test_sqlite_time_veil_tolerates_partial_mini_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_cal: _FakeCal
) -> None:
    """测试用 mini-db 仅含部分表时绝不报错。"""
    mini = tmp_path / "mini_track.db"
    c = sqlite3.connect(mini)
    c.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, close REAL)")
    c.executemany("INSERT INTO kline VALUES (?, ?, ?)", [("000001.SZ", "20261202", 10.0), ("000001.SZ", "20261204", 12.0)])
    c.commit()
    c.close()
    monkeypatch.setattr(paths, "READABLE_DB", {"track_pool.db": mini})
    ctx = _make_ctx(tmp_path, "mini_reader", data_extra={"read": ["track_pool.db"]})

    sim_ctx = SimContext(mode="replay", session_id="s1", as_of_date="20261203", as_of_time="15:00:00")
    with sim_clock.use_sim_context(sim_ctx):
        conn = ctx.db_read("track_pool.db")
        try:
            assert [r["trade_date"] for r in conn.execute("SELECT trade_date FROM kline").fetchall()] == ["20261202"]
        finally:
            conn.close()


# ---------------------------------------------------------------- 4. panel_json Fail-Closed & 写闸门 & 缓存隔离


def test_panel_json_fail_closed_in_replay_and_hook_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_cal: _FakeCal
) -> None:
    pfile = tmp_path / "panel" / "amv_regime_latest.json"
    pfile.parent.mkdir(parents=True)
    pfile.write_text(json.dumps({"state": "live_multi"}), encoding="utf-8")
    monkeypatch.setattr(paths, "READABLE_PANEL", {"amv_regime_latest": pfile})

    ctx = _make_ctx(tmp_path, "preader", data_extra={"panel": ["amv_regime_latest"]})
    # 实盘态原样读磁盘
    assert ctx.panel_json("amv_regime_latest")["state"] == "live_multi"

    sim_ctx = SimContext(mode="replay", session_id="s1", as_of_date="20261203", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sim_ctx):
        # 无钩子 -> Fail-Closed
        with pytest.raises(FileNotFoundError, match="回放态禁读实时快照: amv_regime_latest"):
            ctx.panel_json("amv_regime_latest")

        # 注册钩子：命中返回历史快照，未命中（None）依旧 Fail-Closed
        register_hook(
            "sim.panel_json",
            lambda name, sc: {"state": f"sim:{sc.daily_watermark}"} if name == "amv_regime_latest" else None,
        )
        assert ctx.panel_json("amv_regime_latest") == {"state": "sim:20261202"}

        register_hook("sim.panel_json", lambda name, sc: None)
        with pytest.raises(FileNotFoundError, match="回放态禁读实时快照"):
            ctx.panel_json("amv_regime_latest")


def test_write_fence_blocks_all_production_writes_and_allows_sandbox_redirect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_cal: _FakeCal
) -> None:
    monkeypatch.setattr(paths, "OUT_DIR", tmp_path / "out")
    w_panel = tmp_path / "panel" / "watchlist.json"
    w_panel.parent.mkdir(parents=True)
    w_panel.write_text('{"items": ["live"]}', encoding="utf-8")
    w_state = tmp_path / "state" / "ui_notes.json"
    w_state.parent.mkdir(parents=True)
    w_state.write_text('{"notes": ["live"]}', encoding="utf-8")
    w_misc = tmp_path / "misc" / "kline_indicator_settings.json"
    w_misc.parent.mkdir(parents=True)
    w_misc.write_text('{"live": true}', encoding="utf-8")
    w_jsonl = tmp_path / "panel" / "alert_flow.jsonl"

    monkeypatch.setitem(paths.WRITABLE_PANEL, "watchlist", w_panel)
    monkeypatch.setitem(paths.WRITABLE_STATE, "ui_notes", w_state)
    monkeypatch.setitem(paths.WRITABLE_MISC, "kline_indicator_settings", w_misc)
    monkeypatch.setitem(paths.WRITABLE_JSONL, "alert_flow", w_jsonl)
    monkeypatch.setitem(
        paths.ALLOWED_SUBPROCESSES,
        "demo_cmd",
        paths.SubprocessSpec(cmd=(sys.executable, "-c", "print('ok')"), timeout_s=5.0),
    )

    ctx = _make_ctx(
        tmp_path,
        "writer",
        data_extra={
            "write": ["watchlist"],
            "state": ["ui_notes"],
            "misc": ["kline_indicator_settings"],
            "jsonl": ["alert_flow"],
            "ops_run": True,
            "subprocesses": ["demo_cmd"],
        },
    )

    sim_ctx = SimContext(mode="replay", session_id="s1", as_of_date="20261203", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sim_ctx):
        with pytest.raises(PermissionError, match="SimReadOnly"):
            ctx.panel_write("watchlist", {"items": ["polluted"]})
        with pytest.raises(PermissionError, match="SimReadOnly"):
            with ctx.panel_lock("watchlist"):
                pass
        with pytest.raises(PermissionError, match="SimReadOnly"):
            ctx.state_write("ui_notes", {"notes": ["polluted"]})
        with pytest.raises(PermissionError, match="SimReadOnly"):
            ctx.misc_write("kline_indicator_settings", {"live": False})
        with pytest.raises(PermissionError, match="SimReadOnly"):
            ctx.jsonl_append("alert_flow", {"event": "polluted"})
        with pytest.raises(PermissionError, match="SimReadOnly"):
            ctx.ops_run("any")
        with pytest.raises(PermissionError, match="SimReadOnly"):
            ctx.ops_action("any")
        with pytest.raises(PermissionError, match="SimReadOnly"):
            ctx.run_subprocess("demo_cmd")

        # 确认生产文件一字节未动
        assert json.loads(w_panel.read_text(encoding="utf-8")) == {"items": ["live"]}
        assert json.loads(w_state.read_text(encoding="utf-8")) == {"notes": ["live"]}
        assert json.loads(w_misc.read_text(encoding="utf-8")) == {"live": True}
        assert not w_jsonl.exists()

        # 注册 sim.write_sandbox：仅放行 watchlist，其余仍拒写
        sandbox_file = tmp_path / "sim_sandbox" / "s1_watchlist.json"

        def _sandbox(op: str, name: str, payload: Any, sc: SimContext) -> Any:
            if op == "panel_write" and name == "watchlist":
                sandbox_file.parent.mkdir(parents=True, exist_ok=True)
                sandbox_file.write_text(json.dumps({"sid": sc.session_id, **payload}), encoding="utf-8")
                return sandbox_file
            return None

        register_hook("sim.write_sandbox", _sandbox)
        written = ctx.panel_write("watchlist", {"items": ["sim_only"]})
        assert written == sandbox_file
        assert json.loads(sandbox_file.read_text(encoding="utf-8")) == {"sid": "s1", "items": ["sim_only"]}
        assert json.loads(w_panel.read_text(encoding="utf-8")) == {"items": ["live"]}

        with pytest.raises(PermissionError, match="SimReadOnly"):
            ctx.state_write("ui_notes", {"notes": ["still_blocked"]})


def test_cache_read_and_write_isolated_in_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_cal: _FakeCal
) -> None:
    monkeypatch.setattr(paths, "OUT_DIR", tmp_path / "out")
    ctx = _make_ctx(tmp_path, "cacher")
    live_path = ctx.cache_write("snap", {"from": "live"})
    assert ctx.cache_read("snap") == {"from": "live"}

    sim_ctx = SimContext(mode="replay", session_id="s1", as_of_date="20261203", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sim_ctx):
        with pytest.raises(FileNotFoundError, match="回放态禁读实时缓存"):
            ctx.cache_read("snap")
        # cache_write 静默跳过，既不覆写已有实盘缓存，也不新建文件
        ctx.cache_write("snap", {"from": "replay_should_not_write"})
        ctx.cache_write("brand_new", {"from": "replay"})
        assert not (tmp_path / "out" / "_cache" / "cacher" / "brand_new.json").exists()

    # 切回实盘，原缓存原封不动
    assert json.loads(live_path.read_text(encoding="utf-8")) == {"from": "live"}
    assert ctx.cache_read("snap") == {"from": "live"}


# ---------------------------------------------------------------- 5. trade_clock / quotes / live_quotes / amvlive


def test_trade_clock_transparently_follows_sim_clock(fake_cal: _FakeCal) -> None:
    sim_ctx = SimContext(mode="replay", session_id="s1", as_of_date="20261203", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sim_ctx):
        assert trade_clock.is_trading_day() is True
        assert trade_clock.expected_data_date8() == "20261202"
        assert trade_clock.market_phase() == "intraday"
        assert trade_clock.in_continuous_session() is True
        assert trade_clock.postclose() is False
        assert trade_clock.session_elapsed_seconds() == 3600.0
        assert trade_clock.should_overlay_live("20261202") == (True, "intraday")
        st = trade_clock.status()
        assert st["now"] == "2026-12-03 10:30:00"
        assert st["today"] == "20261203"
        assert st["expected_data_date"] == "20261202"

        # 显式传 now 仍优先生效
        assert trade_clock.market_phase(dt.datetime(2026, 12, 3, 15, 30)) == "post_close"


def test_quotes_live_quotes_and_amvlive_never_connect_in_replay(
    monkeypatch: pytest.MonkeyPatch, fake_cal: _FakeCal
) -> None:
    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("回放态绝不允许触发底层实时连接!")

    from app.plugins.quotes_tdx import client as quotes_tdx_client  # noqa: PLC0415

    monkeypatch.setattr(quotes_tdx_client, "_client", _boom)
    monkeypatch.setattr(quotes, "_provider", _boom)
    monkeypatch.setattr(amvlive, "_provider", _boom)
    live_quotes.live_reset()

    sim_ctx = SimContext(mode="replay", session_id="s1", as_of_date="20261203", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sim_ctx):
        # 无钩子 -> 全部返回安全空值，绝不触碰 _client / _import_target
        assert quotes.call("quotes.get_depth", ["sh600519"]) is None
        assert quotes.depth("sh600519") is None
        assert quotes.today_ticks("sh600519") == []
        assert quotes.minute_bars("sh600519") == []
        assert quotes.daily_bars("sh600519") == []
        assert quotes.index_daily_bars("000001.SH") == []
        assert quotes.stock_aux("sh600519") == {"avg5": None, "circ": None, "limit_up": None, "limit_down": None}
        assert quotes.order_quote("600519.SH") == {}
        assert quotes.order_metrics("sh600519") == {"atr14": None, "ma5": None}
        assert quotes.global_ex_ticks() == {}
        assert quotes.f10_b1_flow("sh600519") == {}
        assert quotes.f10_b1_finance("sh600519") == {}
        assert quotes.money_flow_daily("sh600519") == []
        assert quotes.ths_index_weekly("881101.TI", "20261101") is None
        assert quotes.http_get_text("http://example.com") == (503, "")

        snap = live_quotes.live_snapshot(["600519.SH"])
        assert snap["source"] == "sim:empty"
        assert snap["count"] == 0
        assert snap["quotes"] == {}
        assert live_quotes.live_quote("600519.SH") is None
        assert live_quotes.live_indices() == {}

        assert amvlive.snapshot() is None
        assert amvlive.last_error() is None
        assert amvlive.in_session() is True

        # 注册 sim.quotes / sim.amv_live 钩子 -> 准确委派
        register_hook(
            "sim.quotes",
            lambda method, sc, *a, **kw: (
                {"last": 1500.0, "src": f"sim:{sc.as_of_date}"}
                if method == "order_quote"
                else (
                    {
                        "trade_date": sc.as_of_date,
                        "asof": f"{sc.as_of_date} {sc.as_of_time}",
                        "phase": "intraday",
                        "frozen_close": False,
                        "source": "sim:hook",
                        "count": 1,
                        "quotes": {"600519.SH": {"code": "600519.SH", "price": 1500.0}},
                    }
                    if method == "live_snapshot"
                    else None
                )
            ),
        )
        assert quotes.order_quote("600519.SH") == {"last": 1500.0, "src": "sim:20261203"}
        assert live_quotes.live_quote("600519.SH") == {"code": "600519.SH", "price": 1500.0}

        register_hook(
            "sim.amv_live",
            lambda sc: {"date": sc.as_of_date, "asof": sc.as_of_time, "all_amv": 12345.0, "stocks": {}},
        )
        amv_doc = amvlive.snapshot()
        assert amv_doc is not None and amv_doc["all_amv"] == 12345.0


# ---------------------------------------------------------------- 6. main.py 中间件端到端


def _write_probe_plugin(root: Path, pid: str, *, include_db: bool = False) -> None:
    pdir = root / pid
    pdir.mkdir(parents=True, exist_ok=True)
    m = _manifest_dict(pid, data_extra={"read": ["track_pool.db"]} if include_db else {})
    (pdir / "plugin.json").write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    (pdir / "frontend.js").write_text("export default { cards: [] };\n", encoding="utf-8")
    (pdir / "backend.py").write_text(
        "from fastapi import APIRouter\n"
        "def register(ctx):\n"
        "    r = APIRouter()\n"
        "    @r.get('/state')\n"
        "    def state():\n"
        "        sc = ctx.sim.get_sim_context()\n"
        "        out = {'mode': sc.mode, 'session_id': sc.session_id, 'wm': ctx.sim.daily_watermark(), 'today': ctx.trade_clock.status()['today']}\n"
        "        if 'track_pool.db' in ctx.manifest.data_read:\n"
        "            conn = ctx.db_read('track_pool.db')\n"
        "            try:\n"
        "                out['dates'] = [row['trade_date'] for row in conn.execute('SELECT trade_date FROM kline ORDER BY trade_date').fetchall()]\n"
        "            finally:\n"
        "                conn.close()\n"
        "        return out\n"
        "    return r\n",
        encoding="utf-8",
    )


def test_middleware_pluggable_without_hook_is_100pct_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_cal: _FakeCal
) -> None:
    """最高铁律：无 `sim.clock_resolve` 钩子时，即便带 X-Sim-* 头也 100% 走原实盘行为。"""
    dbs = _build_test_dbs(tmp_path / "dbs")
    monkeypatch.setattr(paths, "READABLE_DB", dbs)
    pdir = tmp_path / "plugins"
    wdir = tmp_path / "web"
    wdir.mkdir()
    (wdir / "shell.html").write_text("<!doctype html>", encoding="utf-8")
    _write_probe_plugin(pdir, "alpha", include_db=True)

    app = create_app(plugins_dir=pdir, web_dir=wdir)
    with TestClient(app) as client:
        res = client.get(
            "/api/p/alpha/state",
            headers={"X-Sim-Session": "s1", "X-Sim-Date": "20261203", "X-Sim-Time": "10:30:00"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["mode"] == "live"
        assert body["dates"] == ["20261202", "20261203", "20261204"]

        # 无钩子时控制面端点不会被 409 拦截（走原有逻辑，如缺参数返回 400）
        r_ctl = client.post(
            "/api/notify/test",
            json={},
            headers={"X-Sim-Session": "s1", "X-Sim-Date": "20261203"},
        )
        assert r_ctl.status_code == 400


def test_middleware_replay_binding_sim_exemption_and_control_plane_409(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_cal: _FakeCal
) -> None:
    dbs = _build_test_dbs(tmp_path / "dbs")
    monkeypatch.setattr(paths, "READABLE_DB", dbs)
    pdir = tmp_path / "plugins"
    wdir = tmp_path / "web"
    wdir.mkdir()
    (wdir / "shell.html").write_text("<!doctype html>", encoding="utf-8")
    _write_probe_plugin(pdir, "alpha", include_db=True)
    _write_probe_plugin(pdir, "sim", include_db=True)

    def _resolver(params: dict[str, Any]) -> SimContext:
        return SimContext(
            mode="replay",
            session_id=params.get("session_id") or "s_hdr",
            as_of_date=params.get("as_of_date") or "20261203",
            as_of_time=params.get("as_of_time") or "10:30:00",
        )

    register_hook("sim.clock_resolve", _resolver)

    app = create_app(plugins_dir=pdir, web_dir=wdir)
    with TestClient(app) as client:
        # 1. 不带 sim header/query -> 实盘态
        r_live = client.get("/api/p/alpha/state")
        assert r_live.status_code == 200
        assert r_live.json()["mode"] == "live"
        assert r_live.json()["dates"] == ["20261202", "20261203", "20261204"]

        # 2. Header 触发回放 -> 绑定 SimContext + SQLite 帷幕生效 + trade_clock 虚化
        r_hdr = client.get(
            "/api/p/alpha/state",
            headers={"X-Sim-Session": "s_hdr", "X-Sim-Date": "20261203", "X-Sim-Time": "10:30:00"},
        )
        assert r_hdr.status_code == 200
        bh = r_hdr.json()
        assert bh["mode"] == "replay"
        assert bh["session_id"] == "s_hdr"
        assert bh["wm"] == "20261202"
        assert bh["today"] == "20261203"
        assert bh["dates"] == ["20261202"]

        # 3. Query 参数同样触发回放（15:00 -> W_daily=20261203）
        r_q = client.get("/api/p/alpha/state?sim_session=s_q&sim_date=20261203&sim_time=15:00:00")
        assert r_q.status_code == 200
        bq = r_q.json()
        assert bq["mode"] == "replay"
        assert bq["wm"] == "20261203"
        assert bq["dates"] == ["20261202", "20261203"]

        # 4. 请求结束后 ContextVar 务必复位回 live
        assert is_replay() is False
        r_after = client.get("/api/p/alpha/state")
        assert r_after.json()["mode"] == "live"

        # 5. /api/p/sim/ 自身请求豁免时间帷幕（即使携带 X-Sim-* 头也不挂帷幕）
        r_sim_self = client.get(
            "/api/p/sim/state",
            headers={"X-Sim-Session": "s_hdr", "X-Sim-Date": "20261203", "X-Sim-Time": "10:30:00"},
        )
        assert r_sim_self.status_code == 200
        bs = r_sim_self.json()
        assert bs["mode"] == "live"
        assert bs["dates"] == ["20261202", "20261203", "20261204"]

        # 6. 回放态硬拦截 5 个实盘控制面端点 -> 409 sim_read_only
        sim_headers = {"X-Sim-Session": "s_hdr", "X-Sim-Date": "20261203", "X-Sim-Time": "10:30:00"}
        for endpoint in (
            "/api/notify/enqueue",
            "/api/notify/test",
            "/api/news/ingest",
            "/api/shell/run-script",
            "/api/shell/restart",
        ):
            r_blk = client.post(endpoint, json={"confirm": True, "title": "x"}, headers=sim_headers)
            assert r_blk.status_code == 409, f"{endpoint} 未返回 409: {r_blk.status_code} {r_blk.text}"
            assert r_blk.json() == {
                "ok": False,
                "error": "sim_read_only",
                "detail": "回放态禁止触发实盘控制面操作",
            }


def test_quotes_hist_call_whitelist_and_live_block(monkeypatch: pytest.MonkeyPatch) -> None:
    """验证 quotes.hist_call 历史/静态白名单放行（含 workdays 别名）与任何实时 RPC 硬拒。"""
    calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    class _FakeSvc:
        def __init__(self, ns: str) -> None:
            self._ns = ns

        def __getattr__(self, name: str):
            def _fn(*args: Any, **kwargs: Any) -> dict[str, Any]:
                calls.append((f"{self._ns}.{name}", args, kwargs))
                return {"called": f"{self._ns}.{name}", "args": args, "kwargs": kwargs}
            return _fn

    class _FakeWorkdays:
        """只暴露真实 eltdx WorkdayService 方法名，以验证别名重映射。"""

        def _rec(self, name: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
            calls.append((f"workdays.{name}", args, kwargs))
            return {"called": f"workdays.{name}", "args": args, "kwargs": kwargs}

        def is_workday(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            return self._rec("is_workday", *args, **kwargs)

        def range(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            return self._rec("range", *args, **kwargs)

        def previous_workday(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            return self._rec("previous_workday", *args, **kwargs)

        def next_workday(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            return self._rec("next_workday", *args, **kwargs)

    class _FakeHistClient:
        bars = _FakeSvc("bars")
        minutes = _FakeSvc("minutes")
        trades = _FakeSvc("trades")
        auctions = _FakeSvc("auctions")
        corporate = _FakeSvc("corporate")
        codes = _FakeSvc("codes")
        helpers = _FakeSvc("helpers")
        workdays = _FakeWorkdays()
        quotes = _FakeSvc("quotes")

        def close(self) -> None:
            pass

    from app.plugins.quotes_tdx import backend as quotes_tdx_backend  # noqa: PLC0415
    from app.plugins.quotes_tdx import client as quotes_tdx_client  # noqa: PLC0415

    register_hook("quotes.provider", quotes_tdx_backend.get_quotes_provider)
    monkeypatch.setattr(quotes_tdx_client, "_HIST_CLIENT", _FakeHistClient())
    try:
        r1 = quotes.hist_call("bars.get", ["sh000001"], period="1m", count=10)
        assert r1["called"] == "bars.get"
        r2 = quotes.hist_call("minutes.history", ["sh000001"], "2025-01-22")
        assert r2["called"] == "minutes.history"
        r3 = quotes.hist_call("workdays.trading_days", "2025-01-01", "2025-01-31")
        assert r3["called"] == "workdays.range"
        r4 = quotes.hist_call("workdays.is_trading_day", "2025-01-22")
        assert r4["called"] == "workdays.is_workday"
        r5 = quotes.hist_call("corporate.adjustment_factors", "sh600519")
        assert r5["called"] == "corporate.adjustment_factors"

        # 实时 RPC 一律抛出 PermissionError
        for forbidden in (
            "quotes.get_depth",
            "quotes.get_snapshots",
            "quotes.get_category_quotes",
            "minutes.today",
            "trades.today",
            "unknown.method",
        ):
            with pytest.raises(PermissionError, match="hist_call"):
                quotes.hist_call(forbidden, "sh600519")
    finally:
        monkeypatch.setattr(quotes_tdx_client, "_HIST_CLIENT", None)


def test_middleware_x_sim_universe_live_passthrough(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_cal: _FakeCal
) -> None:
    """验证实盘态 X-Sim-Universe 透传：无钩子零影响；有钩子时保持 is_replay=False 并传递 session_id，结束复位。"""
    dbs = _build_test_dbs(tmp_path / "dbs")
    monkeypatch.setattr(paths, "READABLE_DB", dbs)
    pdir = tmp_path / "plugins"
    wdir = tmp_path / "web"
    wdir.mkdir()
    (wdir / "shell.html").write_text("<!doctype html>", encoding="utf-8")
    _write_probe_plugin(pdir, "alpha", include_db=True)

    app = create_app(plugins_dir=pdir, web_dir=wdir)
    with TestClient(app) as client:
        # 1. 无 sim.clock_resolve 钩子（sim 禁用/移除）：完全忽略 X-Sim-Universe
        r_no_hook = client.get("/api/p/alpha/state", headers={"X-Sim-Universe": "exp_u1"})
        assert r_no_hook.status_code == 200
        b0 = r_no_hook.json()
        assert b0["mode"] == "live" and not b0["session_id"]
        assert b0["dates"] == ["20261202", "20261203", "20261204"]

        # 2. 注册 sim.clock_resolve 后：X-Sim-Universe 仅透传 session_id，mode 仍为 live（无时间帷幕）
        register_hook("sim.clock_resolve", lambda _p: None)
        r_uni = client.get("/api/p/alpha/state", headers={"X-Sim-Universe": "exp_u1"})
        assert r_uni.status_code == 200
        b1 = r_uni.json()
        assert b1["mode"] == "live" and b1["session_id"] == "exp_u1"
        assert b1["dates"] == ["20261202", "20261203", "20261204"]

        # 3. 请求结束后务必复位
        assert not get_sim_context().session_id
        assert is_replay() is False

