# -*- coding: utf-8 -*-
"""方案 C（极简内置随手问抽屉 + 本地只读 MCP 外挂）自动化单测与守门测试。"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import ai_ask, ai_mcp, ai_service, paths, sim_clock
from app.core.main import create_app


def _seed_workspace(tmp_path: Path, monkeypatch) -> tuple[Path, Path, Path]:
    ws = tmp_path / "ws"
    data = ws / "data"
    panel = data / "panel"
    news_dir = data / "news"
    out = data / "panel_v2"
    (out / "score").mkdir(parents=True)
    (out / "real_ledger").mkdir(parents=True)
    panel.mkdir(parents=True)
    news_dir.mkdir(parents=True)

    monkeypatch.setenv("PANEL_V2_WS", str(ws))
    monkeypatch.setenv("PANEL_V2_DATA_DIR", str(data))
    monkeypatch.setenv("PANEL_V2_OUT_DIR", str(out))

    (panel / "amv_regime_latest.json").write_text(
        json.dumps({"date": "2026-12-14", "state": "偏多", "amv": 152000.0, "ma10": 148000.0, "pct": 1.25}, ensure_ascii=False),
        encoding="utf-8",
    )
    (panel / "position_cap_latest.json").write_text(
        json.dumps({"date": "2026-12-14", "cap_pct": 60, "reason": "偏多环境"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (panel / "amv_mainline_v3_latest.json").write_text(
        json.dumps({
            "by_code": {
                "881121.TI": {"name": "半导体", "grade": "S", "pct": 3.4, "d1": 1.8},
                "881155.TI": {"name": "银行", "grade": "D", "pct": -0.5, "d1": 0.6},
            },
            "stock_summary": {
                "603175": {"role_sector_name": "半导体"},
            },
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (panel / "watchlist.json").write_text(
        json.dumps({
            "groups": [
                {"id": "stock_holdings", "name": "持仓", "kind": "stock"},
                {"id": "default", "name": "自选", "kind": "stock"},
            ],
            "items": [
                {"code": "603175.SH", "name": "超颖电子", "kind": "stock", "group": "stock_holdings"},
                {"code": "000001.SZ", "name": "平安银行", "kind": "stock", "group": "default"},
            ],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (out / "real_ledger" / "ledger.json").write_text(
        json.dumps({
            "positions": [
                {"code": "600519.SH", "code6": "600519", "name": "贵州茅台", "qty": 100, "cost_price": 1500.0},
            ],
            "trades": [],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (out / "score" / "latest.json").write_text(
        json.dumps({
            "meta": {"asof": "2026-12-14"},
            "rows": {
                "603175.SH": {"score": 84.5, "grade": "A", "dna_r3_tox": 0.18},
            },
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (panel / "risk_badges_latest.json").write_text(
        json.dumps({
            "meta": {"m5_asof": "2026-12-14"},
            "by_code": {"603175": {"stealth_dist": False}},
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    # 创建测试只读 news.db
    conn = sqlite3.connect(str(news_dir / "news.db"))
    conn.execute(
        "CREATE TABLE news_raw (uid TEXT PRIMARY KEY, source TEXT, source_ts INTEGER, trade_date TEXT, "
        "time_text TEXT, title TEXT, content TEXT, stock_codes TEXT, stock_names TEXT)"
    )
    conn.execute(
        "CREATE TABLE news_tag (uid TEXT PRIMARY KEY, norm_title TEXT, usability TEXT, usability_reason TEXT)"
    )
    conn.execute(
        "INSERT INTO news_raw VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "cls_001", "cls", 1765700000, "20261214", "14:20",
            "半导体设备国产替代再提速，超颖电子获大单",
            "财联社12月14日电，半导体产业链持续景气，603175.SH 超颖电子与 000001.SZ 获机构关注。",
            "603175.SH 000001.SZ", "超颖电子 平安银行",
        ),
    )
    conn.execute(
        "INSERT INTO news_tag VALUES (?, ?, ?, ?)",
        ("cls_001", "半导体设备国产替代再提速", "U1", "重大订单催化"),
    )
    conn.commit()
    conn.close()
    return ws, data, out


def test_ask_prompts_and_zero_key_prompt_render(tmp_path: Path, monkeypatch) -> None:
    _seed_workspace(tmp_path, monkeypatch)
    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)
    with TestClient(app) as client:
        r = client.get("/api/ai/ask/prompts")
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert "603175" in body["holding_codes"]
        assert "600519" in body["holding_codes"]
        assert body["mcp"]["enabled"] is (ai_mcp.FastMCP is not None)
        assert any(p["id"] == "stock_quick" for p in body["prompts"])

        # 个股无 Key 渲染提示词
        r_stk = client.post("/api/ai/ask/prompt", json={"scope": "stock", "code": "603175.SH", "prompt_id": "stock_deep"})
        assert r_stk.status_code == 200
        j_stk = r_stk.json()
        assert j_stk["ok"] is True
        assert "603175" in j_stk["prompt_text"]
        assert "半导体" in j_stk["prompt_text"]

        # 板块无 Key 渲染提示词
        r_sec = client.post("/api/ai/ask/prompt", json={"scope": "sector", "code": "881121.TI", "name": "半导体"})
        assert r_sec.status_code == 200
        assert "半导体" in r_sec.json()["prompt_text"]

        # 快讯直读 news.db + 穿透持仓/自选
        r_news = client.post("/api/ai/ask/prompt", json={"scope": "news", "uid": "cls_001", "fallback_title": "伪造标题"})
        assert r_news.status_code == 200
        j_news = r_news.json()
        assert "半导体设备国产替代再提速" in j_news["prompt_text"]
        assert "伪造标题" not in j_news["prompt_text"]
        assert "hit_holdings" in j_news["prompt_text"]


def test_ask_stream_sse_and_unconfigured_error(tmp_path: Path, monkeypatch) -> None:
    _seed_workspace(tmp_path, monkeypatch)
    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)

    # 1) 未配置 API Key 时返回友好 error 帧（非 500）
    with TestClient(app) as client:
        r_err = client.post("/api/ai/ask/stream", json={"scope": "stock", "code": "603175.SH"})
        assert r_err.status_code == 200
        assert "event: meta" in r_err.text
        assert "event: error" in r_err.text
        assert '"code": "unconfigured"' in r_err.text

    # 2) Mock 流式生成验证 meta -> reasoning -> delta -> done 帧序与 history 滑窗
    async def _fake_stream(messages, **kwargs):
        assert len(messages) <= 9  # system + first_user + <=6 history + follow-up
        yield {"event": "reasoning", "data": {"delta": "先看主线与排雷"}}
        yield {"event": "delta", "data": {"delta": "超颖电子 603175.SH 处于 S 级半导体主线。"}}
        yield {"event": "done", "data": {"model": "mock-chat", "usage": {}, "latency_ms": 88}}

    monkeypatch.setattr(ai_ask, "stream_chat_completion", _fake_stream)
    with TestClient(app) as client:
        long_hist = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"msg-{i}"} for i in range(12)]
        r_ok = client.post(
            "/api/ai/ask/stream",
            json={"scope": "stock", "code": "603175.SH", "user_query": "支撑位在哪？", "history": long_hist},
        )
        assert r_ok.status_code == 200
        txt = r_ok.text
        assert txt.index("event: meta") < txt.index("event: reasoning") < txt.index("event: delta") < txt.index("event: done")
        assert "603175.SH" in txt


def test_blind_replay_blocks_ask_and_mcp(tmp_path: Path, monkeypatch) -> None:
    _seed_workspace(tmp_path, monkeypatch)
    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)
    tok = sim_clock.set_sim_context(
        sim_clock.SimContext(mode="replay", as_of_date="20261214", as_of_time="10:30:00", blind=True)
    )
    try:
        with TestClient(app) as client:
            r1 = client.post("/api/ai/ask/prompt", json={"scope": "stock", "code": "603175.SH"})
            assert r1.status_code == 409
            assert r1.json()["error"] == "sim_blind_blocked"

            r2 = client.post("/api/ai/ask/stream", json={"scope": "stock", "code": "603175.SH"})
            assert r2.status_code == 409
            assert r2.json()["error"] == "sim_blind_blocked"

            if ai_mcp.FastMCP is not None:
                r_mcp = client.post(
                    "/mcp",
                    headers={"Accept": "application/json, text/event-stream"},
                    json={"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "get_market_overview", "arguments": {}}},
                )
                assert r_mcp.status_code == 200
                assert "sim_blind_blocked" in r_mcp.text
    finally:
        sim_clock.reset_sim_context(tok)


@pytest.mark.skipif(ai_mcp.FastMCP is None, reason="可选依赖 fastmcp 未安装，跳过 /mcp 挂载测试")
def test_mcp_streamable_http_all_six_tools_no_redirect(tmp_path: Path, monkeypatch) -> None:
    _seed_workspace(tmp_path, monkeypatch)
    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)
    hdrs = {"Accept": "application/json, text/event-stream"}

    with TestClient(app, follow_redirects=False) as client:
        # 确认不污染 OpenAPI
        oas = client.get("/openapi.json").json()
        assert "/mcp" not in (oas.get("paths") or {})

        # initialize
        r_init = client.post("/mcp", headers=hdrs, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "1.0"}},
        })
        assert r_init.status_code == 200

        # tools/list
        r_list = client.post("/mcp", headers=hdrs, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        assert r_list.status_code == 200
        tool_names = {t["name"] for t in r_list.json()["result"]["tools"]}
        assert tool_names == {
            "get_market_overview",
            "get_stock_brief",
            "compare_stocks",
            "get_news_detail",
            "get_user_pools",
            "validate_panel_theme",
        }

        def _call(tool: str, args: dict) -> dict:
            resp = client.post("/mcp", headers=hdrs, json={
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": tool, "arguments": args},
            })
            assert resp.status_code == 200
            sc = resp.json()["result"].get("structuredContent")
            if sc is not None:
                return sc
            return json.loads(resp.json()["result"]["content"][0]["text"])

        assert _call("get_market_overview", {})["amv_regime"]["state"] == "偏多"
        assert _call("get_stock_brief", {"code": "603175.SH"})["facts"]["code6"] == "603175"
        assert _call("compare_stocks", {"codes": ["603175.SH", "000001.SZ"]})["count"] == 2
        assert _call("get_news_detail", {"uid": "cls_001"})["facts"]["news"]["usability"] == "U1"
        assert _call("get_news_detail", {"keyword": "半导体"})["count"] == 1
        pools = _call("get_user_pools", {})
        assert len(pools["real_positions"]) == 1

        # 主题模板 + 合法/非法校验
        tpl = _call("validate_panel_theme", {})
        assert tpl["mode"] == "template"
        ok_val = _call("validate_panel_theme", {"theme_json": json.dumps(tpl["template"])})
        assert ok_val["valid"] is True
        bad_val = _call("validate_panel_theme", {"theme_json": json.dumps({"id": "dark", "name": "bad"})})
        assert bad_val["valid"] is False


def test_frontend_static_guards_for_ai_drawer() -> None:
    web = paths.WEB_DIR
    css = (web / "shell_ai_drawer.css").read_text(encoding="utf-8")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css), "shell_ai_drawer.css 不得含裸 hex"
    assert not re.search(r"\b(?:rgba?|hsla?)\s*\(", css), "shell_ai_drawer.css 不得含裸 rgb/rgba/hsl"
    assert "::-webkit-scrollbar" not in css, "shell_ai_drawer.css 不得覆写滚动条"
    assert "data-ai-dock" in css

    chrome = (paths.PLUGINS_DIR / "kline" / "frontend" / "v2" / "host_chrome.js").read_text(encoding="utf-8")
    assert len(chrome.splitlines()) <= 600, "host_chrome.js 须保持 <= 600 行"
    assert "els.aiBtn.hidden = !!masked" in chrome
