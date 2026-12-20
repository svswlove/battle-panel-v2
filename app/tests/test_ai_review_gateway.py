# -*- coding: utf-8 -*-
"""Core 通用 AI 模型接口配置（加密脱敏）与复盘提示词/一键生成网关单测。"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.core import ai_review, ai_service, paths, sim_clock
from app.core.main import create_app


def _seed_ai_ws(tmp_path: Path, monkeypatch) -> tuple[Path, Path, Path]:
    ws = tmp_path / "ws"
    data = ws / "data"
    panel = data / "panel"
    out = data / "panel_v2"
    (out / "score").mkdir(parents=True)
    panel.mkdir(parents=True)
    (ws / "夏天-activity" / "每日复盘").mkdir(parents=True)

    monkeypatch.setenv("PANEL_V2_WS", str(ws))
    monkeypatch.setenv("PANEL_V2_DATA_DIR", str(data))
    monkeypatch.setenv("PANEL_V2_OUT_DIR", str(out))

    (panel / "amv_regime_latest.json").write_text(
        json.dumps({"date": "2026-12-14", "state": "空", "amv": 141441.0, "ma10": 144749.2, "pct": -0.44}, ensure_ascii=False),
        encoding="utf-8",
    )
    (panel / "watchlist.json").write_text(
        json.dumps({
            "groups": [
                {"id": "g_hold", "name": "持仓", "kind": "stock"},
                {"id": "sel_1214", "name": "1214", "kind": "stock"},
            ],
            "items": [
                {"code": "600400.SH", "name": "红豆股份", "kind": "stock", "group": "g_hold"},
                {"code": "603175.SH", "name": "超颖电子", "kind": "stock", "group": "sel_1214"},
            ],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (panel / "selection_latest.json").write_text(
        json.dumps({
            "date": "2026-12-14",
            "groups": [{
                "key": "精选Top30",
                "rows": [
                    {"code": "603175.SH", "code6": "603175", "name": "超颖电子", "pct": 1.2, "mainline": {"g": "C", "sn": "元件"}},
                    {"code": "000001.SZ", "code6": "000001", "name": "平安银行", "pct": -0.2, "mainline": {"g": "D", "sn": "银行"}},
                ],
            }],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    (panel / "risk_badges_latest.json").write_text(
        json.dumps({
            "meta": {"retired": True, "retired_at": "2026-12-19", "note": "5m暗中派发经两年因果回测无排雷力已下线"},
            "by_code": {"603175": {"mae5_p50": -9.9, "stealth_dist": True}},
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    return ws, data, out


def test_ai_config_encrypt_mask_and_clear(tmp_path: Path, monkeypatch) -> None:
    _ws, _data, out = _seed_ai_ws(tmp_path, monkeypatch)
    c0 = ai_service.get_public_config()
    assert c0["ok"] is True
    assert c0["configured"] is False
    assert c0["has_key"] is False

    saved = ai_service.save_config({
        "provider": "deepseek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "api_key": "sk-test-secret-9876",
    })
    assert saved["configured"] is True
    assert saved["has_key"] is True
    assert "sk-test-secret-9876" not in json.dumps(saved)
    assert saved["key_masked"].endswith("9876")

    # 磁盘文件不得明文保存原始 Key
    raw_disk = (out / "state" / "ai_settings.json").read_text(encoding="utf-8")
    assert "sk-test-secret-9876" not in raw_disk

    # 仅改模型时保留原 Key
    saved2 = ai_service.save_config({"provider": "deepseek", "model": "deepseek-reasoner"})
    assert saved2["has_key"] is True
    assert saved2["model"] == "deepseek-reasoner"

    # 清除 Key
    cleared = ai_service.save_config({"clear_key": True})
    assert cleared["has_key"] is False
    assert cleared["configured"] is False


def test_ai_review_prompt_only_checks_user_pools_and_generate_writes_md(tmp_path: Path, monkeypatch) -> None:
    ws, _data, _out = _seed_ai_ws(tmp_path, monkeypatch)
    bundle = ai_review.build_review_prompt_bundle("2026-12-14")
    assert bundle["ok"] is True
    assert bundle["date"] == "2026-12-14"
    ps = bundle["pools_summary"]
    assert ps["holdings_count"] == 1 and ps["holdings"][0]["code6"] == "600400"
    assert ps["today_pool_count"] == 1 and ps["today_pool"][0]["code6"] == "603175"
    assert ps["today_pool"][0]["stealth_dist"] is False
    assert "暗中派发" not in " ".join(ps["today_pool"][0].get("tags") or [])
    assert "平安银行" not in bundle["data_digest"]
    assert "超颖电子" in bundle["agent_prompt"]
    assert "battle-panel" in bundle["skill_install_prompt"]
    assert "每日复盘" in bundle["skill_contract_md"]

    # Mock chat_completion 验证 API 一键直出与缓存失效
    monkeypatch.setattr(
        ai_service,
        "chat_completion",
        lambda messages, **kw: {
            "ok": True,
            "model": "deepseek-chat",
            "content": "```markdown\n# 日复盘 2026-12-14（周一 · 测试直出）\n\n> 🎯 **一句话**：测试成功。\n```",
            "latency_ms": 120,
        },
    )
    gen = ai_review.generate_review_via_api(date="2026-12-14", extra_note="重点看超颖电子", overwrite=True)
    assert gen["ok"] is True
    out_md = ws / "夏天-activity" / "每日复盘" / "日复盘 2026-12-14.md"
    assert out_md.is_file()
    txt = out_md.read_text(encoding="utf-8")
    assert txt.startswith("# 日复盘 2026-12-14")
    assert "```" not in txt


def test_ai_routes_http_and_replay_guard(tmp_path: Path, monkeypatch) -> None:
    _seed_ai_ws(tmp_path, monkeypatch)
    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)
    with TestClient(app) as client:
        r_cfg = client.get("/api/ai/config")
        assert r_cfg.status_code == 200
        assert r_cfg.json()["ok"] is True

        r_pr = client.get("/api/ai/review/prompt?date=2026-12-14")
        assert r_pr.status_code == 200
        assert r_pr.json()["pools_summary"]["today_pool_count"] == 1

        # 回放态禁止修改配置
        tok = sim_clock.set_sim_context(sim_clock.SimContext(mode="replay", as_of_date="20261214", as_of_time="10:30:00"))
        try:
            r_blk = client.post("/api/ai/config", json={"provider": "deepseek", "api_key": "sk-x"})
            assert r_blk.status_code == 409
        finally:
            sim_clock.reset_sim_context(tok)


def test_canonical_review_contract_single_source_and_thin_onboarding(tmp_path: Path) -> None:
    """验证唯一契约源动态抽取 + 首跑引导/空态话术均已转为薄指针且不铺排 Top30。"""
    custom_daily = (
        "# 每日复盘契约\n\n"
        "## 1. 路径\n- path\n\n"
        "## 2. 报头契约\n- SENTINEL_RULE_ALPHA\n\n"
        "## 5. 推荐复盘骨架\n- SENTINEL_RULE_BETA\n\n"
        "## 6. 预警联动\n- SHOULD_NOT_BE_IN_CORE_SPEC\n"
    )
    spec = ai_review._extract_canonical_review_spec(custom_daily)
    assert "SENTINEL_RULE_ALPHA" in spec
    assert "SENTINEL_RULE_BETA" in spec
    assert "SHOULD_NOT_BE_IN_CORE_SPEC" not in spec

    sys_prompt = ai_review._build_system_prompt(custom_daily)
    assert "SENTINEL_RULE_ALPHA" in sys_prompt
    assert "SENTINEL_RULE_BETA" in sys_prompt

    # 首跑引导复盘：不铺排 精选Top30，直接指向工坊与唯一契约
    from tools import seed_starter_docs

    ws = tmp_path / "starter_ws"
    data_dir = ws / "data"
    panel_dir = data_dir / "panel"
    panel_dir.mkdir(parents=True)
    (panel_dir / "amv_regime_latest.json").write_text(
        json.dumps({"date": "2026-12-14", "state": "偏多"}, ensure_ascii=False), encoding="utf-8"
    )
    (panel_dir / "selection_latest.json").write_text(
        json.dumps({
            "date": "2026-12-14",
            "stats": {"hits": 20},
            "groups": [{"key": "精选Top30", "rows": [{"code6": "000001", "name": "平安银行", "pct": 1.2}]}],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    assert seed_starter_docs.seed_review_doc(ws, data_dir, panel_dir, log=lambda *_: None) is True
    starter_md = (ws / "夏天-activity" / "每日复盘" / "日复盘 2026-12-14.md").read_text(encoding="utf-8")
    assert "选股精选速览" not in starter_md
    assert "平安银行" not in starter_md
    assert "✨ AI 复盘 / 提示词" in starter_md
    assert "references/daily-review.md" in starter_md

    # review 404 空态引导话术保留四标签并指向工坊
    from app.plugins.review import backend as review_backend

    guide = review_backend._review_md_guide("2026-12-14", "无文件")
    for lbl in ("原因：", "缺文件：", "放这里：", "怎么生成："):
        assert lbl in guide
    assert "✨ AI 复盘 / 提示词" in guide
    assert "仓库 docs/" not in guide


def test_generate_review_overwrite_guard_dedup_prompt_and_strip_think(tmp_path: Path, monkeypatch) -> None:
    """校验正式复盘防覆盖（409）、starter/demo 允许直接替换、user 不重复契约、剥离 <think>。"""
    ws, _data, _out = _seed_ai_ws(tmp_path, monkeypatch)
    review_dir = ws / "夏天-activity" / "每日复盘"
    target_md = review_dir / "日复盘 2026-12-14.md"

    # 1) _clean_generated_md 自动剥离 <think>...</think>
    cleaned = ai_review._clean_generated_md(
        "<think>内部推理过程\n多行思考</think>\n```markdown\n# 日复盘 2026-12-14（周一 · 实测）\n\n正文内容。\n```",
        "2026-12-14",
        "周一",
    )
    assert "<think>" not in cleaned
    assert "内部推理过程" not in cleaned
    assert cleaned.startswith("# 日复盘 2026-12-14")

    # 2) 已有 formal 正式复盘时，默认 overwrite=False 抛 FileExistsError，HTTP 返回 409
    target_md.write_text(
        "# 日复盘 2026-12-14（周一 · 正式稿）\n\n> 🎯 **一句话**：已有手写正式复盘。\n",
        encoding="utf-8",
    )
    bundle_formal = ai_review.build_review_prompt_bundle("2026-12-14")
    assert bundle_formal["exists"] is True
    assert bundle_formal["existing_kind"] == "formal"
    assert bundle_formal["existing_is_starter"] is False

    try:
        ai_review.generate_review_via_api(date="2026-12-14")
        raise AssertionError("expected FileExistsError for existing formal review")
    except FileExistsError:
        pass

    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)
    with TestClient(app) as client:
        r409 = client.post("/api/ai/review/generate", json={"date": "2026-12-14"})
        assert r409.status_code == 409
        assert r409.json()["ok"] is False
        assert r409.json()["exists"] is True

    # 3) 已有 starter 占位稿时，默认 overwrite=False 允许直接替换；且 user 不重复粘贴契约规范
    target_md.write_text(
        "# 日复盘 2026-12-14（首日真实数据简报）\n\n本文件为首日自动引导版占位稿。\n",
        encoding="utf-8",
    )
    captured_msgs: list[dict] = []

    def _fake_chat(messages, **kw):
        captured_msgs.clear()
        captured_msgs.extend(messages)
        return {
            "ok": True,
            "model": "deepseek-reasoner",
            "content": "<think>先核对大盘</think>\n# 日复盘 2026-12-14（周一 · 替换成功）\n\n新正文。",
            "latency_ms": 95,
        }

    monkeypatch.setattr(ai_service, "chat_completion", _fake_chat)
    res_starter = ai_review.generate_review_via_api(date="2026-12-14")
    assert res_starter["ok"] is True
    assert "替换成功" in target_md.read_text(encoding="utf-8")
    assert "<think>" not in target_md.read_text(encoding="utf-8")
    assert len(captured_msgs) == 2
    sys_txt = captured_msgs[0]["content"]
    usr_txt = captured_msgs[1]["content"]
    assert "AI 复盘六要素核心契约" in sys_txt
    assert "【唯一复盘契约规范" not in usr_txt
    assert "## 0. AI 复盘六要素核心契约" not in usr_txt

    # 4) 已有 demo 占位稿时，默认 overwrite=False 同样允许直接替换
    target_md.write_text(
        "# 日复盘 2026-12-14（DEMO 演示）\n\n本稿基于 DEMO 数据（非真实行情）。\n",
        encoding="utf-8",
    )
    bundle_demo = ai_review.build_review_prompt_bundle("2026-12-14")
    assert bundle_demo["existing_kind"] == "demo"
    res_demo = ai_review.generate_review_via_api(date="2026-12-14")
    assert res_demo["ok"] is True


