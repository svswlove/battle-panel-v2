# -*- coding: utf-8 -*-
"""sim 插件独立可插拔 & 端到端时光机防剧透集成测试。

验证用户核心铁律：「独立插件，随时插拔，不影响其他功能」：
- 测试 A（sim 启用态）：全量 20 插件 ok=True，核心 /api/p/sim/* 端点 200，/_plugins 含 sim 且 nav.label == "模拟道场"；
- 测试 B（sim 禁用/拔出态）：拔除目录 & enabled=False 双态构造 create_app(plugins_dir=...)，
  其余 19 插件全部 ok=True，健康端点全绿，携带 X-Sim-* 回放头时因无 sim.clock_resolve 钩子
  Core 100% 保持 live 态零异常，/api/ledger?mode=paper 与 /api/order/list 100% 正常，
  shell_nav 精确退回原始 13 页签顺序；
- 测试 C（端到端时光机防剧透集成）：启动历史日回放，验证 review 423 封存与破壁解锁、
  news 严格截断 source_ts <= stream_ts、sector/emotion/thermometer/panic/kline/dashboard/ledger
  全量 200 且零未来日期泄露、控制面 /api/notify/enqueue 拦截返回 409、最后 stop 清理会话；
  全程重定向 PANEL_V2_OUT_DIR / PANEL_V2_PAPER_DIR 至 tmp_path，绝不污染真实 data/panel_v2/。
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import contract, paths, sim_clock  # noqa: E402
from app.core import main as core_main  # noqa: E402
from app.core.contract import CORE_VERSION  # noqa: E402

SHELL_NAV_JS = ROOT / "app" / "web" / "shell_nav.js"
NODE_BIN = shutil.which("node")
TZ_CN = dt.timezone(dt.timedelta(hours=8))

ORIGINAL_13_NAV_KEYS = [
    "dashboard::dashboard.main",
    "alert::alert.main",
    "intraday::intraday.main",
    "event::event.main",
    "sector::sector.board",
    "concept::concept.main",
    "review::review.main",
    "watchlist::watchlist.main",
    "selection::selection.main",
    "thermometer::thermometer.main",
    "valuation::valuation.main",
    "daxiao::daxiao.main",
    "ops::ops.main",
]

FULL_14_NAV_KEYS = [
    "dashboard::dashboard.main",
    "alert::alert.main",
    "intraday::intraday.main",
    "event::event.main",
    "sim::sim.main",
    "sector::sector.board",
    "concept::concept.main",
    "review::review.main",
    "watchlist::watchlist.main",
    "selection::selection.main",
    "thermometer::thermometer.main",
    "valuation::valuation.main",
    "daxiao::daxiao.main",
    "ops::ops.main",
]


@pytest.fixture(autouse=True)
def _isolate_hooks_and_sim_ctx():
    """每条用例前后保存并恢复全局钩子表与 SimContext，防跨用例污染。"""
    saved_hooks = dict(contract._HOOKS)
    tok = sim_clock.set_sim_context(sim_clock.LIVE_CONTEXT)
    try:
        yield
    finally:
        sim_clock.reset_sim_context(tok)
        contract._HOOKS.clear()
        contract._HOOKS.update(saved_hooks)


def _isolate_output_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """将插件输出目录与纸面账本目录全部隔离到 tmp_path，绝不污染真实 data/panel_v2/。"""
    real_out = paths.OUT_DIR
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    paper_dir = tmp_path / "paper"
    paper_dir.mkdir(parents=True, exist_ok=True)

    # 拷贝只读 880008 位置序列副本（若存在），使 thermometer/sim 无需触碰真实输出目录即可读全量历史
    real_idx_880008 = real_out / "thermometer" / "index_880008_series.json"
    if real_idx_880008.is_file():
        dst_th = out_dir / "thermometer"
        dst_th.mkdir(parents=True, exist_ok=True)
        shutil.copy2(real_idx_880008, dst_th / "index_880008_series.json")

    monkeypatch.setenv("PANEL_V2_OUT_DIR", str(out_dir))
    monkeypatch.setenv("PANEL_V2_PAPER_DIR", str(paper_dir))
    monkeypatch.setattr(paths, "OUT_DIR", out_dir)
    monkeypatch.setattr(paths, "PANEL_HISTORY_DIR", out_dir / "panel_history")
    monkeypatch.setattr(paths, "PAPER_STATE_DIR", paper_dir)
    return out_dir


def _run_node_nav_keys(plugins_payload: list[dict[str, Any]]) -> list[str]:
    assert NODE_BIN, "需要 node 来实跑 shell_nav.js navItems/flattenCards"
    src = SHELL_NAV_JS.read_text(encoding="utf-8")
    m_nav = re.search(r"const NAV = \[[\s\S]*?\n\];", src)
    assert m_nav, "shell_nav.js 找不到 NAV 定义"

    def _func(name: str) -> str:
        m = re.search(
            rf"(?:const DEFAULT_NAV_ICON =[^\n]*\n+)?function {name}\b[\s\S]*?\n\}}",
            src,
        )
        assert m, f"shell_nav.js 找不到 function {name}"
        return m.group(0)

    rt = "\n\n".join([m_nav.group(0), _func("railIcon"), _func("navItems"), _func("flattenCards")])
    script = (
        f"{rt}\n"
        f"const plugins = {json.dumps(plugins_payload, ensure_ascii=False)};\n"
        "const items = navItems(flattenCards(plugins));\n"
        "process.stdout.write(JSON.stringify(items.map(it => it.key)));\n"
    )
    proc = subprocess.run(
        [NODE_BIN, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(proc.stdout)


def _copy_plugins_without_sim(dst_root: Path, *, include_disabled_sim: bool = False) -> Path:
    """构造临时插件目录：复制除 sim 外其余 19 插件（可选附带 enabled=False 的 sim）。"""
    dst_root.mkdir(parents=True, exist_ok=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "tests")
    for child in sorted((ROOT / "app" / "plugins").iterdir(), key=lambda p: p.name):
        if not child.is_dir() or not (child / "plugin.json").is_file():
            continue
        if child.name == "sim":
            if include_disabled_sim:
                sim_dst = dst_root / "sim"
                shutil.copytree(child, sim_dst, ignore=ignore)
                mf_path = sim_dst / "plugin.json"
                mf = json.loads(mf_path.read_text(encoding="utf-8"))
                mf["enabled"] = False
                mf_path.write_text(json.dumps(mf, ensure_ascii=False, indent=2), encoding="utf-8")
            continue
        shutil.copytree(child, dst_root / child.name, ignore=ignore)
    return dst_root


def _norm_date8(raw: Any) -> str:
    s = str(raw or "").strip()
    m = re.fullmatch(r"(\d{4})-?(\d{2})-?(\d{2})", s)
    if m:
        return f"{m.group(1)}{m.group(2)}{m.group(3)}"
    return ""


def _extract_dates_from_series(items: Any, keys: tuple[str, ...] = ("date", "trade_date", "d", "day")) -> list[str]:
    found: list[str] = []
    if not isinstance(items, list):
        return found
    for it in items:
        if isinstance(it, str):
            d8 = _norm_date8(it)
            if d8:
                found.append(d8)
        elif isinstance(it, dict):
            for k in keys:
                if k in it:
                    d8 = _norm_date8(it.get(k))
                    if d8:
                        found.append(d8)
                        break
    return found


def _assert_no_future_dates_in_tree(obj: Any, max_d8: str, *, _path: str = "root") -> None:
    """递归检查响应载荷中所有明确日期字段均不超过 max_d8（忽略静态断点/元配置键）。"""
    ignore_keys = {
        "break_from", "four_item_first", "updated_at", "generated_at",
        "built_at", "fetched_at", "created_at", "ts",
    }
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ignore_keys:
                continue
            if k in {"date", "trade_date", "asof", "as_of", "as_of_date", "latest_date", "last", "data_date"}:
                d8 = _norm_date8(v)
                if d8:
                    assert d8 <= max_d8, f"未来日期泄露 {_path}.{k}={v!r} > {max_d8}"
            elif k == "dates" and isinstance(v, list):
                for idx, item in enumerate(v):
                    d8 = _norm_date8(item)
                    if d8:
                        assert d8 <= max_d8, f"未来日期泄露 {_path}.dates[{idx}]={item!r} > {max_d8}"
            else:
                _assert_no_future_dates_in_tree(v, max_d8, _path=f"{_path}.{k}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_no_future_dates_in_tree(item, max_d8, _path=f"{_path}[{idx}]")


# ---------------------------------------------------------------- 测试 A：sim 启用态


def test_sim_enabled_full_20_plugins_and_routes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """测试 A：sim 启用态下全量 20 插件 ok=True，核心端点 200，/_plugins 含模拟道场。"""
    _isolate_output_dirs(tmp_path, monkeypatch)
    contract._HOOKS.clear()

    app = core_main.create_app()
    client = TestClient(app)

    # 1. /api/health & /_plugins/health 全绿，20 插件全部 ok=True
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    health_body = r_health.json()
    assert health_body["ok"] is True
    assert health_body["version"] == CORE_VERSION == "0.4.0"
    assert len(health_body["plugins"]) == 20
    assert "sim" in health_body["plugins"]

    r_phealth = client.get("/_plugins/health")
    assert r_phealth.status_code == 200
    phealth = r_phealth.json()
    assert phealth["ok"] is True
    assert phealth["core_version"] == "0.4.0"
    assert len(phealth["plugins"]) == 20
    bad = [(p["id"], p["error"]) for p in phealth["plugins"] if not p["ok"]]
    assert not bad, f"存在加载失败插件: {bad}"

    # 2. /_plugins 含 sim 且 nav.label == "模拟道场"
    r_list = client.get("/_plugins")
    assert r_list.status_code == 200
    plugins = r_list.json()["plugins"]
    assert r_list.json()["errors"] == []
    by_id = {p["id"]: p for p in plugins}
    assert "sim" in by_id
    assert by_id["sim"]["ok"] is True
    assert by_id["sim"]["enabled"] is True
    assert by_id["sim"]["nav"]["label"] == "模拟道场"
    assert by_id["sim"]["nav"]["order"] == 42
    if NODE_BIN:
        assert _run_node_nav_keys(plugins) == FULL_14_NAV_KEYS

    # 3. 核心只读入口全部 200
    for ep in ("/api/p/sim/bootstrap", "/api/p/sim/dojo/scenarios", "/api/p/sim/replay/windows"):
        resp = client.get(ep)
        assert resp.status_code == 200, f"{ep} 返回 {resp.status_code}: {resp.text[:300]}"
        assert resp.json().get("ok") is True, f"{ep} ok != True: {resp.json()}"


# ---------------------------------------------------------------- 测试 B：sim 禁用 / 拔出态


@pytest.mark.parametrize("mode", ["removed", "disabled"])
def test_sim_unplugged_or_disabled_zero_impact(
    mode: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """测试 B：拔出 sim 目录或置 enabled=False 后，其余 19 插件与实盘路由 100% 零影响。"""
    _isolate_output_dirs(tmp_path, monkeypatch)
    contract._HOOKS.clear()

    pdir = _copy_plugins_without_sim(
        tmp_path / f"plugins_{mode}",
        include_disabled_sim=(mode == "disabled"),
    )
    app = core_main.create_app(plugins_dir=pdir)
    client = TestClient(app)

    # 1. 绝无 sim.clock_resolve 等时光机钩子残留
    assert contract.get_hook("sim.clock_resolve") is None
    assert contract.get_hook("sim.panel_json") is None
    assert contract.get_hook("sim.quotes") is None

    # 2. /api/health 与 /_plugins/health 全绿，其余 19 插件全部 ok=True
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    hbody = r_health.json()
    assert hbody["ok"] is True
    assert "sim" not in hbody["plugins"]
    assert len(hbody["plugins"]) == 19

    r_phealth = client.get("/_plugins/health")
    assert r_phealth.status_code == 200
    ph = r_phealth.json()
    assert ph["ok"] is True
    enabled_recs = [p for p in ph["plugins"] if p["enabled"]]
    assert len(enabled_recs) == 19
    assert all(p["ok"] is True for p in ph["plugins"])
    if mode == "disabled":
        sim_rec = next(p for p in ph["plugins"] if p["id"] == "sim")
        assert sim_rec["enabled"] is False
        assert sim_rec["ok"] is True

    # 3. 即使携带 X-Sim-Session / X-Sim-Date 回放头，因无 sim.clock_resolve 钩子，Core 100% 保持 live 态零异常
    spoof_headers = {
        "X-Sim-Session": "fake-unplugged-session",
        "X-Sim-Date": "20261203",
        "X-Sim-Time": "10:30:00",
    }
    assert client.get("/api/health", headers=spoof_headers).status_code == 200
    assert sim_clock.is_replay() is False

    # 4. /api/ledger?mode=paper 与 /api/order/list 等原有路由 100% 正常（带/不带回放头均正常）
    for hdrs in ({}, spoof_headers):
        r_ledger = client.get("/api/ledger?mode=paper", headers=hdrs)
        assert r_ledger.status_code == 200, f"ledger failed ({mode}, {hdrs}): {r_ledger.text[:300]}"
        assert r_ledger.json().get("mode") == "paper"

        r_orders = client.get("/api/order/list", headers=hdrs)
        assert r_orders.status_code == 200, f"order/list failed ({mode}, {hdrs}): {r_orders.text[:300]}"
        assert r_orders.json().get("ok") is True

    # 原 sim 路由自然 404（已拔出/禁用）
    assert client.get("/api/p/sim/bootstrap").status_code == 404

    # 5. shell_nav 侧栏精确退回原始 13 个页签顺序
    plugins = client.get("/_plugins").json()["plugins"]
    if NODE_BIN:
        assert _run_node_nav_keys(plugins) == ORIGINAL_13_NAV_KEYS


# ---------------------------------------------------------------- 测试 C：端到端时光机防剧透集成


def test_e2e_replay_time_veil_and_anti_spoiler(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """测试 C：真实历史日 20261203 10:30:00 端到端回放，严防未来数据泄露并守住控制面 409。"""
    out_dir = _isolate_output_dirs(tmp_path, monkeypatch)
    contract._HOOKS.clear()

    # 确认本地具备真实测试日数据（缺库环境优雅 skip，实盘环境全量必跑）
    if not (paths.db_path("track_pool.db") and paths.db_path("track_pool.db").is_file()):
        pytest.skip("本地缺少 track_pool.db，跳过端到端真实历史回放测试")

    review_dir = paths.text_dir("daily_review")
    has_review_1203 = bool(review_dir and (review_dir / "日复盘 2026-12-03.md").is_file())
    has_review_1202 = bool(review_dir and (review_dir / "日复盘 2026-12-02.md").is_file())

    app = core_main.create_app()
    client = TestClient(app)

    target_date = "20261203"
    target_iso = "2026-12-03"
    watermark_d8 = "20261202"
    watermark_iso = "2026-12-02"
    target_time = "10:30:00"
    stream_ts_limit = int(dt.datetime(2026, 12, 3, 10, 30, 0, tzinfo=TZ_CN).timestamp())

    # 1. 启动时光机战役并推进至 10:30:00
    r_start = client.post(
        "/api/p/sim/replay/start",
        json={"start_date": target_date, "campaign_days": 5, "name": "E2E防剧透验收战役"},
    )
    assert r_start.status_code == 200, r_start.text[:400]
    start_body = r_start.json()
    assert start_body["ok"] is True
    sid = start_body["session"]["session_id"]
    assert sid

    try:
        r_step = client.post(
            "/api/p/sim/replay/step",
            json={"session_id": sid, "target_time": target_time, "ignore_breakpoints": True},
        )
        assert r_step.status_code == 200, r_step.text[:400]
        assert r_step.json()["session"]["as_of_time"] == target_time

        replay_headers = {
            "X-Sim-Session": sid,
            "X-Sim-Date": target_date,
            "X-Sim-Time": target_time,
        }

        # 2. review：未揭晓前当天 423 封存、默认只看 <= T-1；未来日恒 423
        r_rev_today = client.get(f"/api/review.md?date={target_iso}", headers=replay_headers)
        assert r_rev_today.status_code == 423, f"未揭晓前请求当天复盘应 423，实际 {r_rev_today.status_code}: {r_rev_today.text[:200]}"
        assert r_rev_today.json().get("sealed") is True

        r_rev_future = client.get("/api/review.md?date=2026-12-04", headers=replay_headers)
        assert r_rev_future.status_code == 423
        assert r_rev_future.json().get("sealed") is True

        if has_review_1202:
            r_rev_default = client.get("/api/review.md", headers=replay_headers)
            assert r_rev_default.status_code == 200, r_rev_default.text[:200]
            assert r_rev_default.json()["date"] <= watermark_iso

        # 3. news：严禁返回 source_ts > stream_ts 的未来快讯（且日期 <= 20261203）
        r_news_meta = client.get(f"/api/p/news/meta?date={target_date}", headers=replay_headers)
        if r_news_meta.status_code == 200:
            nmeta = r_news_meta.json()
            assert nmeta["latest_date"] <= target_date
            assert all(d <= target_date for d in (nmeta.get("dates") or []))
            as_of_ts = (nmeta.get("health") or {}).get("as_of_ts")
            if as_of_ts is not None:
                assert int(as_of_ts) <= stream_ts_limit, f"news meta as_of_ts 泄露未来: {as_of_ts} > {stream_ts_limit}"

        r_news_list = client.get(
            f"/api/p/news/list?view=all&date={target_date}&limit=200",
            headers=replay_headers,
        )
        assert r_news_list.status_code == 200, r_news_list.text[:300]
        nrows = r_news_list.json().get("rows") or []
        for row in nrows:
            ts_val = int(row.get("source_ts") or 0)
            assert ts_val <= stream_ts_limit, f"快讯未来泄露: uid={row.get('uid')} source_ts={ts_val} > {stream_ts_limit}"
            assert str(row.get("trade_date") or "") <= target_date

        # 查询未来日快讯必须为空集
        r_news_fut = client.get("/api/p/news/list?view=all&date=20261204&limit=50", headers=replay_headers)
        assert r_news_fut.status_code == 200
        assert r_news_fut.json().get("rows") == []

        # 4. sector/rank：200 且最大日期 <= W_daily (20261202)
        r_sec = client.get("/api/p/sector/rank", headers=replay_headers)
        assert r_sec.status_code == 200, r_sec.text[:300]
        sec_body = r_sec.json()
        _assert_no_future_dates_in_tree(sec_body, watermark_d8, _path="sector.rank")

        # 5. emotion/payload & thermometer/dims & thermometer/meta：200 且无 > W_daily 日期泄露
        r_emo = client.get("/api/p/emotion/payload", headers=replay_headers)
        assert r_emo.status_code == 200, r_emo.text[:300]
        emo_body = r_emo.json()
        _assert_no_future_dates_in_tree(emo_body, watermark_d8, _path="emotion.payload")
        hist_dates = _extract_dates_from_series(emo_body.get("history") or emo_body.get("series") or [])
        assert all(d <= watermark_d8 for d in hist_dates), f"emotion 历史序列含未来日: {max(hist_dates)}"

        r_th_meta = client.get("/api/p/thermometer/meta", headers=replay_headers)
        assert r_th_meta.status_code == 200, r_th_meta.text[:300]
        _assert_no_future_dates_in_tree(r_th_meta.json(), watermark_d8, _path="thermometer.meta")

        r_th_dims = client.get("/api/p/thermometer/dims", headers=replay_headers)
        assert r_th_dims.status_code == 200, r_th_dims.text[:300]
        _assert_no_future_dates_in_tree(r_th_dims.json(), watermark_d8, _path="thermometer.dims")

        # 6. /api/panic：200 且无 > W_daily 日期泄露
        r_panic = client.get("/api/panic", headers=replay_headers)
        assert r_panic.status_code == 200, r_panic.text[:300]
        panic_body = r_panic.json()
        _assert_no_future_dates_in_tree(panic_body, watermark_d8, _path="panic")

        # 7. /api/p/kline/bars/600519.SH：200 且所有 bar 日期 <= 20261203（含盘中合成日K，零未来日）
        r_kline = client.get("/api/p/kline/bars/600519.SH", headers=replay_headers)
        assert r_kline.status_code == 200, r_kline.text[:300]
        kline_body = r_kline.json()
        k_bars = kline_body.get("bars") or []
        assert len(k_bars) > 0
        k_dates = _extract_dates_from_series(k_bars, keys=("time", "date", "trade_date"))
        assert k_dates, "kline bars 缺少可解析日期"
        assert max(k_dates) <= target_date, f"kline 泄露未来 K 线: {max(k_dates)} > {target_date}"

        # 8. /api/p/dashboard/dashboard：200 且无 > 20261203 日期泄露
        r_dash = client.get("/api/p/dashboard/dashboard", headers=replay_headers)
        assert r_dash.status_code == 200, r_dash.text[:300]
        _assert_no_future_dates_in_tree(r_dash.json(), target_date, _path="dashboard")

        # 9. /api/ledger?mode=paper：200 且路由至战役宇宙零异常
        r_ledger = client.get("/api/ledger?mode=paper", headers=replay_headers)
        assert r_ledger.status_code == 200, r_ledger.text[:300]
        ledger_body = r_ledger.json()
        assert ledger_body.get("mode") == "paper"
        _assert_no_future_dates_in_tree(ledger_body, target_date, _path="ledger")

        # 10. 控制面 POST /api/notify/enqueue 带回放头被 Core 拦截返回 409
        r_notify = client.post(
            "/api/notify/enqueue",
            headers=replay_headers,
            json={"title": "sim-replay-guard-test", "body": "must be blocked with 409"},
        )
        assert r_notify.status_code == 409, f"回放态控制面应返回 409，实际 {r_notify.status_code}: {r_notify.text[:200]}"
        assert r_notify.json().get("error") == "sim_read_only"

        # 11. 破壁揭晓：调 POST /api/p/sim/replay/reveal 后带 X-Sim-Reveal: 1 立刻解锁当天复盘！
        r_rev = client.post("/api/p/sim/replay/reveal", json={"session_id": sid})
        assert r_rev.status_code == 200, r_rev.text[:300]
        assert r_rev.json()["session"]["revealed"] is True

        revealed_headers = {
            "X-Sim-Session": sid,
            "X-Sim-Date": target_date,
            "X-Sim-Time": "15:00:00",
            "X-Sim-Reveal": "1",
        }
        if has_review_1203:
            r_rev_unlocked = client.get(f"/api/review.md?date={target_iso}", headers=revealed_headers)
            assert r_rev_unlocked.status_code == 200, f"破壁揭晓后当天复盘应解锁 200，实际 {r_rev_unlocked.status_code}: {r_rev_unlocked.text[:200]}"
            assert r_rev_unlocked.json()["date"] == target_iso

        # 揭晓后未来日（T+1）仍须保持 423 封存
        r_rev_still_future = client.get("/api/review.md?date=2026-12-04", headers=revealed_headers)
        assert r_rev_still_future.status_code == 423
    finally:
        # 12. 清理回放会话，确认仅落盘于 tmp_path
        r_stop = client.post("/api/p/sim/replay/stop", json={"session_id": sid})
        assert r_stop.status_code == 200
        assert r_stop.json().get("active") is False

    assert client.get("/api/p/sim/replay/active").json().get("active") is False
    assert (out_dir / "sim").is_dir()
