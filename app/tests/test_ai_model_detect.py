# -*- coding: utf-8 -*-
"""AI 模型一键检测、能力识别与思考强度（reasoning_effort）参数单测。"""
from __future__ import annotations

import io
import json
import re
import urllib.error
from pathlib import Path

from fastapi.testclient import TestClient

from app.core import ai_ask, ai_service, paths, sim_clock
from app.core.main import create_app


def _iso_out(tmp_path: Path, monkeypatch) -> Path:
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PANEL_V2_OUT_DIR", str(out))
    return out


def test_inspect_model_capabilities_four_modes_and_meta() -> None:
    c_flash = ai_service.inspect_model_capabilities("gemini-2.5-flash")
    assert c_flash["thinking_mode"] == "effort"
    assert c_flash["thinking_levels"] == ["auto", "off", "low", "medium", "high"]
    assert c_flash["vision"] is True

    c_o3 = ai_service.inspect_model_capabilities("o3-mini")
    assert c_o3["thinking_mode"] == "effort"
    assert "off" not in c_o3["thinking_levels"]

    c_qwen = ai_service.inspect_model_capabilities("qwen3-32b")
    assert c_qwen["thinking_mode"] == "toggle"
    assert "off" in c_qwen["thinking_levels"]

    c_r1 = ai_service.inspect_model_capabilities("deepseek-reasoner")
    assert c_r1["thinking_mode"] == "fixed"
    assert c_r1["thinking_levels"] == ["auto"]

    c_chat = ai_service.inspect_model_capabilities("deepseek-chat")
    assert c_chat["thinking_mode"] == "none"
    assert c_chat["vision"] is False

    # 接口元数据 supported_parameters 动态识别未知新模型
    c_meta = ai_service.inspect_model_capabilities(
        "brand-new-model-x",
        raw_meta={"supported_parameters": ["reasoning_effort", "temperature"], "capabilities": {"vision": True}},
    )
    assert c_meta["thinking_mode"] == "effort"
    assert c_meta["vision"] is True


def test_build_reasoning_params_provider_safe() -> None:
    assert ai_service.build_reasoning_params("gemini-2.5-flash", "https://generativelanguage.googleapis.com/v1beta/openai", "auto") == {}
    assert ai_service.build_reasoning_params("gemini-2.5-flash", "https://generativelanguage.googleapis.com/v1beta/openai", "off") == {"reasoning_effort": "none"}
    assert ai_service.build_reasoning_params("gemini-2.5-flash", "https://generativelanguage.googleapis.com/v1beta/openai", "high") == {"reasoning_effort": "high"}
    assert ai_service.build_reasoning_params("o3", "https://api.openai.com/v1", "off") == {"reasoning_effort": "low"}
    assert ai_service.build_reasoning_params("qwen3-32b", "https://dashscope.aliyuncs.com/compatible-mode/v1", "off") == {"enable_thinking": False}
    assert ai_service.build_reasoning_params("qwen3-32b", "https://dashscope.aliyuncs.com/compatible-mode/v1", "high") == {
        "enable_thinking": True,
        "thinking_budget": 12288,
    }
    assert ai_service.build_reasoning_params("deepseek-chat", "https://api.deepseek.com/v1", "high") == {}
    assert ai_service.build_reasoning_params("deepseek-reasoner", "https://api.deepseek.com/v1", "high") == {}


def test_detect_models_filter_gemini_strip_chat_url_and_ollama_fallback(tmp_path: Path, monkeypatch) -> None:
    _iso_out(tmp_path, monkeypatch)
    seen_urls: list[str] = []

    def _fake_get(url: str, api_key: str, timeout_s: float = 20.0):
        seen_urls.append(url)
        if url.endswith("/api/tags"):
            return {"models": [{"name": "qwen3:14b"}, {"name": "bge-m3:latest"}]}
        if "127.0.0.1:11434" in url:
            raise RuntimeError("404")
        return {
            "data": [
                {"id": "models/gemini-2.5-flash"},
                {"id": "models/text-embedding-004"},
                {"id": "models/gemini-2.5-pro"},
            ]
        }

    monkeypatch.setattr(ai_service, "_http_get_json", _fake_get)

    # 1) 小白误贴 /chat/completions 后缀 + Gemini models/ 前缀清理 + 非对话过滤
    res = ai_service.detect_models({
        "provider": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "api_key": "sk-gem-test",
    })
    assert res["ok"] is True
    assert res["base_url"] == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert seen_urls[-1] == "https://generativelanguage.googleapis.com/v1beta/openai/models"
    ids = [m["id"] for m in res["models"]]
    assert ids == ["gemini-2.5-flash", "gemini-2.5-pro"]
    assert res["filtered_out"] == 1
    assert res["thinking_count"] == 2

    # 2) 本地 Ollama /v1/models 失败时自动回退 /api/tags
    res_local = ai_service.detect_models({
        "provider": "local",
        "base_url": "http://127.0.0.1:11434/v1",
    })
    assert res_local["ok"] is True
    assert [m["id"] for m in res_local["models"]] == ["qwen3:14b"]
    assert res_local["models"][0]["thinking_mode"] == "toggle"


def test_http_models_route_config_effort_and_replay_guard(tmp_path: Path, monkeypatch) -> None:
    _iso_out(tmp_path, monkeypatch)
    monkeypatch.setattr(
        ai_service,
        "_http_get_json",
        lambda url, api_key, timeout_s=20.0: {
            "data": [{"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}],
        },
    )
    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)
    with TestClient(app) as client:
        # 1) 保存配置含 reasoning_effort
        saved = client.post(
            "/api/ai/config",
            json={
                "provider": "gemini",
                "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                "model": "gemini-2.5-flash",
                "reasoning_effort": "high",
                "api_key": "sk-secret-key-1234",
            },
        )
        assert saved.status_code == 200
        sj = saved.json()
        assert sj["base_url"] == "https://generativelanguage.googleapis.com/v1beta/openai"
        assert sj["reasoning_effort"] == "high"
        assert sj["model_capabilities"]["thinking_mode"] == "effort"

        # 2) 表单留空 Key 时自动复用已保存加密 Key 检测模型
        det = client.post(
            "/api/ai/models",
            json={"provider": "deepseek", "base_url": "https://api.deepseek.com/v1", "api_key": ""},
        )
        assert det.status_code == 200
        dj = det.json()
        assert dj["ok"] is True
        assert {m["id"] for m in dj["models"]} == {"deepseek-chat", "deepseek-reasoner"}

        # 3) 回放态拦截 /api/ai/models
        tok = sim_clock.set_sim_context(sim_clock.SimContext(mode="replay", as_of_date="20261214", as_of_time="10:30:00"))
        try:
            r409 = client.post("/api/ai/models", json={"base_url": "https://api.deepseek.com/v1"})
            assert r409.status_code == 409
        finally:
            sim_clock.reset_sim_context(tok)


def test_chat_completion_retries_without_reasoning_param_on_400(tmp_path: Path, monkeypatch) -> None:
    _iso_out(tmp_path, monkeypatch)
    ai_service.save_config({
        "provider": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-flash",
        "reasoning_effort": "high",
        "api_key": "sk-test-retry",
    })
    sent_payloads: list[dict] = []

    class _Resp:
        def __init__(self, body: dict):
            self._raw = json.dumps(body).encode("utf-8")

        def read(self):
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_urlopen(req, timeout=120.0):
        body = json.loads(req.data.decode("utf-8"))
        sent_payloads.append(body)
        if "reasoning_effort" in body:
            raise urllib.error.HTTPError(
                req.full_url,
                400,
                "Bad Request",
                hdrs=None,
                fp=io.BytesIO(b'{"error":{"message":"unknown parameter: reasoning_effort"}}'),
            )
        return _Resp({"model": "gemini-2.5-flash", "choices": [{"message": {"content": "OK"}}]})

    monkeypatch.setattr(ai_service.urllib.request, "urlopen", _fake_urlopen)
    res = ai_service.chat_completion([{"role": "user", "content": "hi"}])
    assert res["ok"] is True
    assert res["content"] == "OK"
    assert len(sent_payloads) == 2
    assert sent_payloads[0].get("reasoning_effort") == "high"
    assert "reasoning_effort" not in sent_payloads[1]


def test_frontend_settings_module_guards() -> None:
    from app.tests.test_fe_esm_syntax import _find_undeclared

    web = paths.WEB_DIR
    for name in ("shell_ai_settings.js", "shell_ai.js", "shell_ai_drawer.js"):
        src = (web / name).read_text(encoding="utf-8")
        assert _find_undeclared(src) == [], f"{name} 存在未声明标识符"
        assert len(src.splitlines()) <= 600, f"{name} 超过 600 行"

    css = (web / "shell_ai_drawer.css").read_text(encoding="utf-8")
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css)
    assert not re.search(r"\b(?:rgba?|hsla?)\s*\(", css)
    assert "::-webkit-scrollbar" not in css
