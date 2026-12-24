# -*- coding: utf-8 -*-
"""sim 插件独立可插拔 & V2 核心链路端到端回归测试。

验证用户核心铁律：「独立插件，随时插拔，不影响其他功能」：
- 测试 A（sim 启用态）：全量 20 插件 ok=True，核心 /api/p/sim/* 端点 200，/_plugins 含 sim 且 nav.label == "模拟道场"；
- 测试 B（sim 禁用/拔出态）：拔除目录 & enabled=False 双态构造 create_app(plugins_dir=...)，
  其余 19 插件全部 ok=True，健康端点全绿，携带 X-Sim-Universe / X-Sim-Session / X-Sim-Date 回放头时
  因无 sim.clock_resolve 钩子 Core 100% 保持 live 态零异常，dashboard / kline / alert / selection /
  intraday / paper 全部零异常，shell_nav 精确退回原始 13 页签顺序；
- 测试 C（端到端时光机防剧透集成）：启动历史日回放，验证 review 423 封存与破壁解锁、
  news 严格截断 source_ts <= stream_ts、sector/emotion/thermometer/panic/kline/dashboard/ledger
  全量 200 且零未来日期泄露、控制面 /api/notify/enqueue 拦截返回 409、最后 stop 清理会话；
- 测试 D（V2 回放态核心链路与预警沙盒隔离）：验证 /api/p/amv/live 200、/api/intraday.json 200
  且含 market_quotes 与 market_turnover、/api/selection 与 /api/selection_etf 正常返回可买标的、
  /api/p/alert/alert/list 返回 sim_replay=True 且写预警仅落 tmp_path 会话沙盒零触碰实盘 alert_plan_persistent.json；
- 测试 E（V2 道场自由/分时做T全链路）：验证 POST /dojo/start（自由+分时做T模式）+ /kline + /intraday
  + /checkpoint / /restore / /cond_order（新增、撤单与步进自动触发）全通；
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
    "intraday::intraday.main",
    "thermometer::thermometer.main",
    "sector::sector.board",
    "daxiao::daxiao.main",
    "watchlist::watchlist.main",
    "selection::selection.main",
    "review::review.main",
    "dashboard::dashboard.main",
    "agent_arena::agent_arena.main",
    "alert::alert.main",
    "ops::ops.main",
]

FULL_14_NAV_KEYS = list(ORIGINAL_13_NAV_KEYS)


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


def _run_node_nav_items(plugins_payload: list[dict[str, Any]]) -> list[dict[str, Any]]:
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
        "process.stdout.write(JSON.stringify(items));\n"
    )
    proc = subprocess.run(
        [NODE_BIN, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(proc.stdout)


def _run_node_nav_keys(plugins_payload: list[dict[str, Any]]) -> list[str]:
    return [it["key"] for it in _run_node_nav_items(plugins_payload)]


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

    # 1. /api/health & /_plugins/health 全绿，全量现役插件全部 ok=True
    expected_total = len(core_main.discover_plugin_dirs(paths.PLUGINS_DIR))
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    health_body = r_health.json()
    assert health_body["ok"] is True
    assert health_body["version"] == CORE_VERSION
    assert len(health_body["plugins"]) == expected_total and expected_total >= 21
    assert "sim" in health_body["plugins"]

    r_phealth = client.get("/_plugins/health")
    assert r_phealth.status_code == 200
    phealth = r_phealth.json()
    assert phealth["ok"] is True
    assert phealth["core_version"] == CORE_VERSION
    assert len(phealth["plugins"]) == expected_total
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
        nav_items = _run_node_nav_items(plugins)
        assert [it["key"] for it in nav_items] == FULL_14_NAV_KEYS
        dash_nav = next(it for it in nav_items if it["key"] == "dashboard::dashboard.main")
        assert dash_nav["label"] == "账户 / 道场"
        assert [st["key"] for st in (dash_nav.get("subTabs") or [])] == [
            "dashboard::dashboard.main",
            "sim::sim.main",
        ]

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

    # 2. /api/health 与 /_plugins/health 全绿，其余全部插件 ok=True
    expected_without_sim = len(core_main.discover_plugin_dirs(paths.PLUGINS_DIR)) - 1
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    hbody = r_health.json()
    assert hbody["ok"] is True
    assert "sim" not in hbody["plugins"]
    assert len(hbody["plugins"]) == expected_without_sim

    r_phealth = client.get("/_plugins/health")
    assert r_phealth.status_code == 200
    ph = r_phealth.json()
    assert ph["ok"] is True
    enabled_recs = [p for p in ph["plugins"] if p["enabled"]]
    assert len(enabled_recs) == expected_without_sim
    assert all(p["ok"] is True for p in ph["plugins"])
    if mode == "disabled":
        sim_rec = next(p for p in ph["plugins"] if p["id"] == "sim")
        assert sim_rec["enabled"] is False
        assert sim_rec["ok"] is True

    # 3. 即使携带 X-Sim-Universe / X-Sim-Session / X-Sim-Date 回放头，因无 sim.clock_resolve 钩子，Core 100% 保持 live 态零异常
    spoof_headers = {
        "X-Sim-Universe": "fake-unplugged-universe",
        "X-Sim-Session": "fake-unplugged-session",
        "X-Sim-Date": "20261203",
        "X-Sim-Time": "10:30:00",
    }
    universe_only_headers = {
        "X-Sim-Universe": "fake-unplugged-universe",
    }
    for hdrs in (spoof_headers, universe_only_headers):
        assert client.get("/api/health", headers=hdrs).status_code == 200
        assert sim_clock.is_replay() is False
        assert sim_clock.get_sim_context().mode == "live"
        assert sim_clock.get_sim_context().session_id == ""

    # 4. dashboard / kline / alert / selection / intraday / paper 全部零异常且保持 live 态（带/不带回放与宇宙头均正常）
    for hdrs in ({}, spoof_headers, universe_only_headers):
        # paper
        r_ledger = client.get("/api/ledger?mode=paper", headers=hdrs)
        assert r_ledger.status_code == 200, f"ledger failed ({mode}, {hdrs}): {r_ledger.text[:300]}"
        assert r_ledger.json().get("mode") == "paper"

        r_orders = client.get("/api/order/list", headers=hdrs)
        assert r_orders.status_code == 200, f"order/list failed ({mode}, {hdrs}): {r_orders.text[:300]}"
        assert r_orders.json().get("ok") is True

        # dashboard
        r_dash_h = client.get("/api/p/dashboard/health", headers=hdrs)
        assert r_dash_h.status_code == 200, f"dashboard/health failed ({mode}, {hdrs}): {r_dash_h.text[:300]}"
        r_dash = client.get("/api/p/dashboard/dashboard", headers=hdrs)
        assert r_dash.status_code == 200, f"dashboard failed ({mode}, {hdrs}): {r_dash.text[:300]}"
        assert isinstance(r_dash.json(), dict)

        # kline
        r_kline = client.get("/api/p/kline/bars/600519.SH?limit=30", headers=hdrs)
        assert r_kline.status_code == 200, f"kline failed ({mode}, {hdrs}): {r_kline.text[:300]}"
        assert isinstance(r_kline.json().get("bars"), list)

        # alert（必须非回放态）
        r_alert = client.get("/api/p/alert/alert/list", headers=hdrs)
        assert r_alert.status_code == 200, f"alert/list failed ({mode}, {hdrs}): {r_alert.text[:300]}"
        alert_body = r_alert.json()
        assert alert_body.get("ok") is True
        assert alert_body.get("sim_replay") is not True

        # selection
        r_sel = client.get("/api/selection", headers=hdrs)
        assert r_sel.status_code == 200, f"selection failed ({mode}, {hdrs}): {r_sel.text[:300]}"
        assert isinstance(r_sel.json(), dict)

        r_sel_etf = client.get("/api/selection_etf", headers=hdrs)
        assert r_sel_etf.status_code == 200, f"selection_etf failed ({mode}, {hdrs}): {r_sel_etf.text[:300]}"
        assert isinstance(r_sel_etf.json(), dict)

        # intraday
        r_intra_h = client.get("/api/p/intraday/health", headers=hdrs)
        assert r_intra_h.status_code == 200, f"intraday/health failed ({mode}, {hdrs}): {r_intra_h.text[:300]}"
        r_intra_json = client.get("/api/intraday.json", headers=hdrs)
        assert r_intra_json.status_code in (200, 404, 503), f"intraday.json unexpected {r_intra_json.status_code}"
        if (paths.PANEL_DIR / "intraday.json").is_file():
            assert r_intra_json.status_code == 200, f"intraday.json failed ({mode}, {hdrs}): {r_intra_json.text[:300]}"

        # 请求结束后核心时钟始终保持 live 态无残留
        assert sim_clock.is_replay() is False
        assert sim_clock.get_sim_context().session_id == ""

    # 原 sim 路由自然 404（已拔出/禁用）
    assert client.get("/api/p/sim/bootstrap").status_code == 404

    # 5. shell_nav 侧栏保持 10 项结构，dashboard 回退为「仪表盘」且 subTabs 不再含 sim::sim.main
    plugins = client.get("/_plugins").json()["plugins"]
    if NODE_BIN:
        nav_items = _run_node_nav_items(plugins)
        assert [it["key"] for it in nav_items] == ORIGINAL_13_NAV_KEYS
        dash_nav = next(it for it in nav_items if it["key"] == "dashboard::dashboard.main")
        assert dash_nav["label"] == "仪表盘"
        assert "sim::sim.main" not in [st["key"] for st in (dash_nav.get("subTabs") or [])]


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

        # 6. /api/panic：200 且遵循 V3 实时恐慌度防未来口径（无 > target_date 日期、盘中 2 维 limit_down=None、分时 <= 10:30）
        r_panic = client.get("/api/panic", headers=replay_headers)
        assert r_panic.status_code == 200, r_panic.text[:300]
        panic_body = r_panic.json()
        _assert_no_future_dates_in_tree(panic_body, target_date, _path="panic")
        assert panic_body.get("ok") is True
        assert panic_body.get("mode") == "live", f"盘中回放 /api/panic 应为 live，实际 {panic_body.get('mode')}"
        assert panic_body.get("trade_date") == target_date
        p_intra = panic_body.get("intraday_series") or []
        assert len(p_intra) > 0, "盘中回放 /api/panic intraday_series 不应为空"
        assert all(str(pt.get("t") or "") <= "10:30" for pt in p_intra), f"panic 分时泄露未来分钟: {p_intra[-1]}"
        assert str(p_intra[-1].get("t") or "") <= "10:30"
        assert all(pt.get("limit_down") is None and pt.get("limit_down_pct") is None for pt in p_intra), (
            "盘中 panic intraday_series 不得假填 limit_down=0"
        )
        ld_item = next((it for it in (panic_body.get("items") or []) if isinstance(it, dict) and it.get("key") == "limit_down"), None)
        assert ld_item is not None and ld_item.get("value") is None and ld_item.get("count") is None, (
            f"盘中 panic 头部 limit_down 必须为 None，绝不假填 0: {ld_item}"
        )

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


# ---------------------------------------------------------------- 测试 D：V2 回放态核心链路与预警沙盒隔离


def test_v2_replay_core_chain_and_alert_sandbox(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """测试 D：V2 回放态核心链路（amv/live 200、intraday.json 200、selection/etf 可买标的、alert 沙盒隔离）。"""
    out_dir = _isolate_output_dirs(tmp_path, monkeypatch)
    contract._HOOKS.clear()

    if not (paths.db_path("track_pool.db") and paths.db_path("track_pool.db").is_file()):
        pytest.skip("本地缺少 track_pool.db，跳过 V2 回放核心链路测试")

    # 记录实盘 alert_plan_persistent.json 基线快照，验证回放读写 100% 零污染生产文件
    prod_alert_path = paths.PANEL_DIR / "alert_plan_persistent.json"
    prod_existed = prod_alert_path.is_file()
    prod_bytes_before = prod_alert_path.read_bytes() if prod_existed else None
    prod_mtime_before = prod_alert_path.stat().st_mtime_ns if prod_existed else None

    app = core_main.create_app()
    client = TestClient(app)

    target_date = "20261203"
    target_time = "10:30:00"

    r_start = client.post(
        "/api/p/sim/replay/start",
        json={"start_date": target_date, "campaign_days": 5, "name": "V2核心链路验收战役"},
    )
    assert r_start.status_code == 200, r_start.text[:400]
    sid = r_start.json()["session"]["session_id"]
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

        # 1. GET /api/p/amv/live 返回 200（不再 503！）且无未来日期泄露
        r_amv_live = client.get("/api/p/amv/live", headers=replay_headers)
        assert r_amv_live.status_code == 200, f"amv/live 应 200，实际 {r_amv_live.status_code}: {r_amv_live.text[:300]}"
        amv_body = r_amv_live.json()
        assert amv_body.get("source") == "sim:replay"
        assert isinstance(amv_body.get("all"), dict)
        _assert_no_future_dates_in_tree(amv_body, target_date, _path="amv.live")

        # 2. GET /api/intraday.json 返回 200 且含 market_quotes 与 market_turnover（不再 404！）
        r_intraday = client.get("/api/intraday.json", headers=replay_headers)
        assert r_intraday.status_code == 200, f"intraday.json 应 200，实际 {r_intraday.status_code}: {r_intraday.text[:300]}"
        intra_body = r_intraday.json()
        assert intra_body.get("source") == "sim:replay"
        assert isinstance(intra_body.get("market_quotes"), list) and len(intra_body["market_quotes"]) > 0
        assert isinstance(intra_body.get("market_turnover"), dict)
        assert "progress" in intra_body["market_turnover"]
        assert "series_today" in intra_body["market_turnover"]
        _assert_no_future_dates_in_tree(intra_body, target_date, _path="intraday.json")

        # 3. GET /api/selection 与 GET /api/selection_etf 在回放态正常返回可买标的
        r_sel = client.get("/api/selection", headers=replay_headers)
        assert r_sel.status_code == 200, f"selection 应 200，实际 {r_sel.status_code}: {r_sel.text[:300]}"
        sel_body = r_sel.json()
        sel_groups = sel_body.get("groups") or []
        sel_rows = [
            row
            for grp in sel_groups
            if isinstance(grp, dict)
            for row in (grp.get("rows") or [])
            if isinstance(row, dict)
        ]
        assert len(sel_rows) > 0, f"回放态 /api/selection 应返回可买个股标的: {sel_body.keys()}"
        assert all(row.get("code") or row.get("ts_code") for row in sel_rows[:5])
        _assert_no_future_dates_in_tree(sel_body, target_date, _path="selection")

        r_sel_etf = client.get("/api/selection_etf", headers=replay_headers)
        assert r_sel_etf.status_code == 200, f"selection_etf 应 200，实际 {r_sel_etf.status_code}: {r_sel_etf.text[:300]}"
        etf_body = r_sel_etf.json()
        assert etf_body.get("ok") is True
        etf_rows = etf_body.get("rows") or []
        assert len(etf_rows) > 0, f"回放态 /api/selection_etf 应返回可买 ETF 标的: {etf_body}"
        assert all(row.get("code") for row in etf_rows[:5])
        _assert_no_future_dates_in_tree(etf_body, target_date, _path="selection_etf")

        # 4. GET /api/p/alert/alert/list 返回 sim_replay: True 且沙盒独立不写实盘 alert_plan_persistent.json
        r_alert_list = client.get("/api/p/alert/alert/list", headers=replay_headers)
        assert r_alert_list.status_code == 200, f"alert/list 应 200，实际 {r_alert_list.status_code}: {r_alert_list.text[:300]}"
        al_body = r_alert_list.json()
        assert al_body.get("ok") is True
        assert al_body.get("sim_replay") is True
        assert (al_body.get("channels") or {}).get("qq") is False
        assert (al_body.get("paths") or {}).get("store") == "sim:sandbox"

        # 在回放沙盒新增一条个股预警，验证落盘于 tmp_path 会话沙盒且不碰实盘文件
        r_alert_add = client.post(
            "/api/p/alert/alert/write",
            headers=replay_headers,
            json={
                "action": "add",
                "code": "600519.SH",
                "name": "贵州茅台",
                "type": "PRICE_BELOW",
                "value": 1200.0,
                "note": "V2沙盒隔离验收",
            },
        )
        assert r_alert_add.status_code == 200, r_alert_add.text[:300]
        add_body = r_alert_add.json()
        assert add_body.get("ok") is True, f"回放沙盒新增预警失败: {add_body}"
        added_dp_id = add_body.get("dp_id")
        assert added_dp_id

        r_alert_after = client.get("/api/p/alert/alert/list", headers=replay_headers)
        assert r_alert_after.status_code == 200
        replay_dp_ids = [p.get("dp_id") for p in (r_alert_after.json().get("plans") or [])]
        assert added_dp_id in replay_dp_ids

        # 实盘视图绝不包含沙盒预警，且实盘文件字节与 mtime 100% 未变更
        r_alert_live = client.get("/api/p/alert/alert/list")
        assert r_alert_live.status_code == 200
        assert r_alert_live.json().get("sim_replay") is not True
        live_dp_ids = [p.get("dp_id") for p in (r_alert_live.json().get("plans") or [])]
        assert added_dp_id not in live_dp_ids

        sandbox_file = out_dir / "sim" / "universes" / sid / "sim_alerts.json"
        assert sandbox_file.is_file(), f"预期沙盒预警文件不存在: {sandbox_file}"
        assert prod_alert_path.is_file() == prod_existed
        if prod_existed:
            assert prod_alert_path.stat().st_mtime_ns == prod_mtime_before
            assert prod_alert_path.read_bytes() == prod_bytes_before
    finally:
        r_stop = client.post("/api/p/sim/replay/stop", json={"session_id": sid})
        assert r_stop.status_code == 200


# ---------------------------------------------------------------- 测试 E：V2 道场自由/分时做T全链路


def test_v2_dojo_http_free_intraday_t_checkpoint_restore_and_cond_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """测试 E：POST /dojo/start（自由+分时做T）+ /kline + /intraday + /checkpoint + /restore + /cond_order 全通。"""
    out_dir = _isolate_output_dirs(tmp_path, monkeypatch)
    contract._HOOKS.clear()

    if not (paths.db_path("track_pool.db") and paths.db_path("track_pool.db").is_file()):
        pytest.skip("本地缺少 track_pool.db，跳过 V2 道场全链路测试")

    app = core_main.create_app()
    client = TestClient(app)

    # 1. 自由训练模式启动 + /kline 验证
    r_free = client.post(
        "/api/p/sim/dojo/start",
        json={
            "mode": "free",
            "blind": False,
            "ts_code": "600519.SH",
            "start_date": "20261203",
            "initial_cash": 1_000_000.0,
        },
    )
    assert r_free.status_code == 200, r_free.text[:400]
    free_body = r_free.json()
    assert free_body.get("ok") is True
    free_uid = free_body["uid"]
    assert free_body["session"]["blind"] is False
    assert free_body["session"]["train_mode"] == "free"

    r_free_kl = client.get(f"/api/p/sim/dojo/{free_uid}/kline?period=d&limit=60")
    assert r_free_kl.status_code == 200, r_free_kl.text[:300]
    free_kl = r_free_kl.json()
    assert free_kl.get("version") == "kline-2"
    assert free_kl.get("code") == "600519.SH"
    assert len(free_kl.get("bars") or []) >= 5

    # 2. 分时做T模式启动（50% 隔夜可卖底仓）
    r_start = client.post(
        "/api/p/sim/dojo/start",
        json={
            "mode": "intraday",
            "blind": False,
            "ts_code": "600519.SH",
            "start_date": "20261203",
            "base_pos_pct": 50,
            "initial_cash": 1_000_000.0,
        },
    )
    assert r_start.status_code == 200, r_start.text[:400]
    start_body = r_start.json()
    assert start_body.get("ok") is True
    uid = start_body["uid"]
    sess = start_body["session"]
    assert sess["train_mode"] == "intraday"
    assert sess["blind"] is False
    assert sess["sim_time"] == "09:31:00"
    assert sess["t_cost"] is not None and sess["t_cost"]["enabled"] is True
    assert sess["position"] is not None and sess["position"]["available_qty"] >= 200
    assert float(sess["position"].get("avg_cost") or 0.0) > 0.0

    # 3. 推进 30 分钟后验证 /kline 与 /intraday v2 同构接口（09:31 + 30m = 10:01）
    r_step30 = client.post(f"/api/p/sim/dojo/{uid}/step", json={"step": "30m"})
    assert r_step30.status_code == 200, r_step30.text[:300]
    assert r_step30.json()["session"]["sim_time"] == "10:01:00"

    r_kl = client.get(f"/api/p/sim/dojo/{uid}/kline?period=d&limit=60")
    assert r_kl.status_code == 200, r_kl.text[:300]
    kl = r_kl.json()
    assert kl.get("version") == "kline-2"
    assert kl.get("code") == "600519.SH"
    assert len(kl.get("bars") or []) >= 5
    assert kl.get("t_cost") is not None

    r_intra = client.get(f"/api/p/sim/dojo/{uid}/intraday")
    assert r_intra.status_code == 200, r_intra.text[:300]
    intra = r_intra.json()
    assert intra.get("ok") is True
    assert (intra.get("session") or {}).get("slot_count") == 241
    assert len(intra.get("points") or []) >= 1
    assert intra.get("pre_close") is not None and intra.get("last") is not None
    assert intra.get("t_cost") is not None

    # 4. 保存存档点 -> 卖出做T -> 回档验证状态完全还原
    r_cp = client.post(f"/api/p/sim/dojo/{uid}/checkpoint", json={"label": "早盘10点存档"})
    assert r_cp.status_code == 200, r_cp.text[:300]
    cp_body = r_cp.json()
    assert cp_body.get("ok") is True
    cp_id = cp_body["checkpoint"]["id"]
    cash_at_cp = cp_body["session"]["account"]["cash"]
    qty_at_cp = cp_body["session"]["position"]["qty"]

    r_sell = client.post(
        f"/api/p/sim/dojo/{uid}/order",
        json={"side": "SELL", "position_pct": 0.5, "order_type": "market"},
    )
    assert r_sell.status_code == 200, r_sell.text[:300]
    sell_body = r_sell.json()
    assert sell_body.get("ok") is True
    assert sell_body["session"]["position"]["qty"] < qty_at_cp
    assert len(sell_body["session"]["executions"]) == 1

    r_restore = client.post(f"/api/p/sim/dojo/{uid}/restore", json={"checkpoint_id": cp_id})
    assert r_restore.status_code == 200, r_restore.text[:300]
    restored = r_restore.json()
    assert restored.get("ok") is True
    assert restored["session"]["account"]["cash"] == pytest.approx(cash_at_cp, abs=0.01)
    assert restored["session"]["position"]["qty"] == qty_at_cp
    assert len(restored["session"]["executions"]) == 0

    # 5. 条件单新增 + 撤单 + 步进自动触发成交全通
    r_cond_cancel_add = client.post(
        f"/api/p/sim/dojo/{uid}/cond_order",
        json={"type": "stop_loss", "side": "SELL", "qty": 100, "trigger_price": 10.0, "note": "待撤测试"},
    )
    assert r_cond_cancel_add.status_code == 200, r_cond_cancel_add.text[:300]
    c_body1 = r_cond_cancel_add.json()
    assert c_body1.get("ok") is True
    cid1 = c_body1["cond_order"]["cond_id"]

    r_cond_cancel = client.post(f"/api/p/sim/dojo/{uid}/cond_order/{cid1}/cancel")
    assert r_cond_cancel.status_code == 200, r_cond_cancel.text[:300]
    assert r_cond_cancel.json().get("ok") is True

    r_cond_trig = client.post(
        f"/api/p/sim/dojo/{uid}/cond_order",
        json={"type": "take_profit", "side": "SELL", "qty": 100, "trigger_price": 1.0, "note": "必触发验收"},
    )
    assert r_cond_trig.status_code == 200, r_cond_trig.text[:300]
    assert r_cond_trig.json().get("ok") is True

    r_step1d = client.post(f"/api/p/sim/dojo/{uid}/step", json={"step": "1d"})
    assert r_step1d.status_code == 200, r_step1d.text[:300]
    step1d_body = r_step1d.json()
    assert any(ev.get("type") == "cond_executed" for ev in (step1d_body.get("events") or [])), (
        f"预期条件单在推进 1d 后自动触发成交，实际 events={step1d_body.get('events')}"
    )
    assert (out_dir / "sim" / "universes" / uid).is_dir()
