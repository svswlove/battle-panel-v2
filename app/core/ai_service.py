# -*- coding: utf-8 -*-
"""核心通用 AI 模型网关（OpenAI 兼容 · 本机 DPAPI 加密落盘 · 供复盘/快讯/个股问 AI 共用）。"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.core import paths, stock_extract

_REASONING_MODEL_TOKENS = ("r1", "reasoner", "qwq", "o1", "o3", "o4")
REASONING_EFFORTS: tuple[str, ...] = ("auto", "off", "low", "medium", "high")
REASONING_EFFORT_OPTIONS: list[dict[str, str]] = [
    {"id": "auto", "label": "默认"}, {"id": "off", "label": "关闭"},
    {"id": "low", "label": "轻度"}, {"id": "medium", "label": "标准"}, {"id": "high", "label": "深度"},
]
_NON_CHAT_MODEL_TOKENS = (
    "embedding", "rerank", "whisper", "tts", "dall-e", "flux", "sdxl", "stable-diffusion",
    "moderation", "transcribe", "speech", "bge-", "jina-embeddings", "text-embedding",
    "imagen", "veo", "realtime-audio",
)
_REASONING_ERR_HINTS = ("reasoning_effort", "enable_thinking", "thinking_budget", "thinking", "unknown", "extra_forbidden", "unsupported", "unrecognized", "invalid_request_error")
_MAX_IMAGE_BYTES = 6 * 1024 * 1024
_VISION_ERR_HINTS = ("image", "vision", "multimodal", "image_url", "unknown variant", "unsupported", "does not support", "not support", "invalid_request_error", "expected a string", "http 400", "http 422")

PROVIDER_PRESETS: list[dict[str, Any]] = [
    {"id": "deepseek", "label": "DeepSeek（推荐）", "base_url": "https://api.deepseek.com/v1", "default_model": "deepseek-chat", "key_optional": False},
    {"id": "siliconflow", "label": "硅基流动 SiliconFlow", "base_url": "https://api.siliconflow.cn/v1", "default_model": "deepseek-ai/DeepSeek-V3", "key_optional": False},
    {"id": "dashscope", "label": "通义千问 / 阿里云百炼", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "default_model": "qwen-plus", "key_optional": False},
    {"id": "openai", "label": "OpenAI", "base_url": "https://api.openai.com/v1", "default_model": "gpt-4o-mini", "key_optional": False},
    {"id": "gemini", "label": "Google Gemini（OpenAI 兼容）", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "default_model": "gemini-2.5-flash", "key_optional": False},
    {"id": "local", "label": "本地 Ollama / Workbuddy 网关", "base_url": "http://127.0.0.1:11434/v1", "default_model": "qwen2.5:14b", "key_optional": True},
    {"id": "custom", "label": "自定义 OpenAI 兼容接口", "base_url": "", "default_model": "", "key_optional": False},
]
_PRESET_MAP: dict[str, dict[str, Any]] = {p["id"]: p for p in PROVIDER_PRESETS}


def _normalize_effort(raw: Any) -> str:
    val = str(raw or "auto").strip().lower()
    return val if val in REASONING_EFFORTS else "auto"


def _normalize_base_url(base_url: str) -> str:
    b = str(base_url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/models"):
        if b.lower().endswith(suffix):
            b = b[: -len(suffix)].rstrip("/")
    return b


def _is_reasoning_model(model: str) -> bool:
    ml = str(model or "").strip().lower()
    return any(tok in ml for tok in _REASONING_MODEL_TOKENS) or inspect_model_capabilities(ml)["thinking_mode"] in ("effort", "toggle", "fixed")


def inspect_model_capabilities(model: str, *, base_url: str = "", raw_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    mid = str(model or "").strip()
    ml = mid.lower()
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    sup_params, caps_obj = meta.get("supported_parameters"), meta.get("capabilities")
    meta_has_reasoning = (
        isinstance(sup_params, list)
        and bool({str(x).strip().lower() for x in sup_params} & {"reasoning", "reasoning_effort", "include_reasoning", "thinking", "enable_thinking"})
    ) or (isinstance(caps_obj, dict) and bool(caps_obj.get("thinking") or caps_obj.get("reasoning")))

    effort_tokens = ("o1", "o3", "o4", "gpt-5", "gemini-2.5", "gemini-3", "gemini-4", "claude-3-7", "claude-3.7", "claude-sonnet-4", "claude-opus-4", "grok-3-mini", "grok-4")
    toggle_tokens = ("qwen3", "qwen-plus", "qwen-max", "qwen-turbo", "glm-4.5", "glm-4.6", "glm-4.7", "glm-z1", "doubao-seed", "doubao-1-5-thinking", "doubao-1.5-thinking", "kimi-k2-thinking", "deepseek-v3.1", "deepseek-v3.2", "hunyuan-t1")
    fixed_tokens = ("deepseek-reasoner", "deepseek-r1", "-r1", "/r1", "qwq", "marco-o1", "thinking")
    no_off = any(tok in ml for tok in ("gemini-2.5-pro", "o1", "o3", "o4"))

    if any(tok in ml for tok in effort_tokens) or meta_has_reasoning:
        mode = "effort"
        levels = ["auto", "low", "medium", "high"] if no_off else ["auto", "off", "low", "medium", "high"]
        label = "🧠 可调思考"
        hint = "支持按档位调节思考强度（该模型不可完全关闭思考；盘中速问建议选轻度，深度分析选标准/深度）。" if no_off else "支持自由调节思考强度（盘中速问建议选关闭/轻度，复盘与深度分析选标准/深度）。"
    elif any(tok in ml for tok in toggle_tokens):
        mode, levels, label = "toggle", ["auto", "off", "low", "medium", "high"], "🧠 可开关思考"
        hint = "支持开启/关闭深度思考（盘中速问建议关闭，复杂分析可开标准/深度）。"
    elif any(tok in ml for tok in fixed_tokens):
        mode, levels, label = "fixed", ["auto"], "🧠 固定深度思考"
        hint = "该模型内置固定深度思考，开箱即推理，无需手动调档。"
    else:
        mode, levels, label = "none", ["auto"], "⚡ 标准快答"
        hint = "常规快速对话模型，响应快、无独立思考强度档位。"

    vision_tokens = ("gpt-4o", "gpt-5", "gemini-2", "gemini-3", "gemini-4", "claude-3", "claude-4", "-vl", "vision", "glm-4v", "qwen-vl", "pixtral", "llava")
    arch = meta.get("architecture")
    meta_vision = (isinstance(caps_obj, dict) and bool(caps_obj.get("vision"))) or (
        isinstance(arch, dict) and (
            "image" in str(arch.get("modality") or "").lower()
            or (isinstance(arch.get("input_modalities"), list) and "image" in [str(x).lower() for x in arch["input_modalities"]])
        )
    )
    return {
        "id": mid, "thinking_mode": mode, "thinking_levels": levels,
        "thinking_label": label, "thinking_hint": hint,
        "vision": bool(meta_vision or any(tok in ml for tok in vision_tokens)),
    }


def build_reasoning_params(model: str, base_url: str, reasoning_effort: str) -> dict[str, Any]:
    eff = _normalize_effort(reasoning_effort)
    if eff == "auto":
        return {}
    caps = inspect_model_capabilities(model, base_url=base_url)
    mode = caps["thinking_mode"]
    if mode == "effort":
        if eff == "off":
            return {"reasoning_effort": "none" if "off" in caps["thinking_levels"] else "low"}
        return {"reasoning_effort": eff}
    if mode == "toggle":
        if eff == "off":
            return {"enable_thinking": False}
        out: dict[str, Any] = {"enable_thinking": True}
        if "dashscope" in str(base_url or "").lower():
            out["thinking_budget"] = {"low": 1024, "medium": 4096, "high": 12288}[eff]
        return out
    return {}


def _settings_path() -> Path:
    env_out = os.environ.get("PANEL_V2_OUT_DIR")
    return (Path(env_out).expanduser().resolve() if env_out else paths.OUT_DIR) / "state" / "ai_settings.json"


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_call(data: bytes, protect: bool) -> bytes | None:
    if os.name != "nt":
        return None
    try:
        fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
        in_blob, out_blob = _DATA_BLOB(len(data), ctypes.create_string_buffer(data, len(data))), _DATA_BLOB()
        if not fn(ctypes.byref(in_blob), None, None, None, None, 0x01, ctypes.byref(out_blob)):
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception:  # noqa: BLE001
        return None


def _dpapi_protect(raw: bytes) -> bytes | None:
    return _dpapi_call(raw, True)


def _dpapi_unprotect(enc: bytes) -> bytes | None:
    return _dpapi_call(enc, False)


def _encrypt_secret(secret: str) -> str:
    if not secret:
        return ""
    raw = secret.encode("utf-8")
    prot = _dpapi_protect(raw)
    return ("dpapi:" + base64.b64encode(prot).decode("ascii")) if prot is not None else ("b64:" + base64.b64encode(raw).decode("ascii"))


def _decrypt_secret(token: str) -> str:
    s = str(token or "").strip()
    if not s:
        return ""
    try:
        if s.startswith("dpapi:"):
            dec = _dpapi_unprotect(base64.b64decode(s[6:]))
            return dec.decode("utf-8") if dec is not None else ""
        return base64.b64decode(s[4:]).decode("utf-8") if s.startswith("b64:") else s
    except Exception:  # noqa: BLE001
        return ""


def _mask_key(secret: str) -> str:
    s = str(secret or "").strip()
    return "" if not s else ((s[:2] + "••••") if len(s) <= 8 else (s[:4] + "••••" + s[-4:]))


def _is_local_url(url: str) -> bool:
    try:
        return (urlparse(url).hostname or "").lower() in ("127.0.0.1", "localhost", "::1")
    except Exception:  # noqa: BLE001
        return False


def _load_raw() -> dict[str, Any]:
    p = _settings_path()
    if not p.is_file():
        return {}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _write_raw(doc: dict[str, Any]) -> None:
    p = _settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def _resolve_runtime(override: dict[str, Any] | None = None) -> dict[str, Any]:
    raw, ov = _load_raw(), override if isinstance(override, dict) else {}
    provider = str(ov.get("provider") or raw.get("provider") or "deepseek").strip().lower()
    preset = _PRESET_MAP.get(provider) or _PRESET_MAP["deepseek"]
    base_url = _normalize_base_url(str(ov["base_url"] if ov.get("base_url") is not None else (raw.get("base_url") or preset["base_url"])))
    model = str(ov["model"] if ov.get("model") is not None else (raw.get("model") or preset["default_model"])).strip()
    effort = _normalize_effort(ov["reasoning_effort"] if ov.get("reasoning_effort") is not None else raw.get("reasoning_effort"))
    api_key = str(ov["api_key"]).strip() if ov.get("api_key") else _decrypt_secret(str(raw.get("api_key_enc") or ""))
    return {
        "provider": provider, "base_url": base_url, "model": model, "reasoning_effort": effort,
        "api_key": api_key, "key_optional": bool(preset.get("key_optional")) or _is_local_url(base_url),
        "updated_at": str(raw.get("updated_at") or ""),
    }


def get_public_config() -> dict[str, Any]:
    rt = _resolve_runtime()
    has_key = bool(rt["api_key"])
    return {
        "ok": True, "configured": bool(rt["base_url"] and rt["model"] and (has_key or rt["key_optional"])),
        "provider": rt["provider"], "base_url": rt["base_url"], "model": rt["model"],
        "reasoning_effort": rt["reasoning_effort"], "reasoning_efforts": REASONING_EFFORT_OPTIONS,
        "model_capabilities": inspect_model_capabilities(rt["model"], base_url=rt["base_url"]),
        "has_key": has_key, "key_optional": rt["key_optional"], "key_masked": _mask_key(rt["api_key"]),
        "updated_at": rt["updated_at"], "presets": PROVIDER_PRESETS,
    }


def save_config(body: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ValueError("配置参数必须是 JSON 对象")
    raw = _load_raw()
    provider = str(body.get("provider") or raw.get("provider") or "deepseek").strip().lower()
    preset = _PRESET_MAP.get(provider) or _PRESET_MAP["custom"]
    base_url = _normalize_base_url(str(body["base_url"] if body.get("base_url") is not None else (raw.get("base_url") or preset["base_url"])))
    model = str(body["model"] if body.get("model") is not None else (raw.get("model") or preset["default_model"])).strip()
    effort = _normalize_effort(body["reasoning_effort"] if body.get("reasoning_effort") is not None else raw.get("reasoning_effort"))
    if base_url:
        parsed = urlparse(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Base URL 必须以 http:// 或 https:// 开头且含合法主机名")
    new_key = str(body.get("api_key") or "").strip()
    enc_key = "" if body.get("clear_key") else (_encrypt_secret(new_key) if new_key else str(raw.get("api_key_enc") or ""))
    _write_raw({
        "schema_version": "1.0.0", "provider": provider, "base_url": base_url, "model": model,
        "reasoning_effort": effort, "api_key_enc": enc_key, "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    return get_public_config()


def _build_chat_url(base_url: str) -> str:
    return _normalize_base_url(base_url) + "/chat/completions"


def _build_models_url(base_url: str) -> str:
    return _normalize_base_url(base_url) + "/models"


def _read_http_err(exc: urllib.error.HTTPError) -> str:
    try:
        return exc.read().decode("utf-8", errors="replace")[:300]
    except Exception:  # noqa: BLE001
        return ""


def _http_get_json(url: str, api_key: str, timeout_s: float = 20.0) -> Any:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "BattlePanel-v2/1.0", "Authorization": f"Bearer {api_key or 'EMPTY'}"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw_txt = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        eb = _read_http_err(exc)
        if exc.code == 401:
            raise RuntimeError(f"API Key 认证失败（HTTP 401）：请核对密钥是否正确。{eb}") from exc
        if exc.code == 404:
            raise RuntimeError(f"该接口未开放模型列表端点（HTTP 404）：可选择「手动输入模型名」。{eb}") from exc
        raise RuntimeError(f"获取模型列表返回 HTTP {exc.code}：{eb or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接到 {url}：{exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError(f"获取模型列表超时（>{int(timeout_s)}s），请检查网络或代理。") from exc
    try:
        return json.loads(raw_txt)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"模型列表返回非 JSON 响应：{raw_txt[:200]}") from exc


def _is_non_chat_model(model_id: str) -> bool:
    return any(tok in model_id.lower() for tok in _NON_CHAT_MODEL_TOKENS)


def detect_models(override: dict[str, Any] | None = None) -> dict[str, Any]:
    rt = _resolve_runtime(override)
    base_url, api_key = rt["base_url"], rt["api_key"]
    if not base_url:
        raise ValueError("请先填写 API 地址（Base URL）。")
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Base URL 必须以 http:// 或 https:// 开头且含合法主机名。")
    if not api_key and not rt["key_optional"]:
        raise ValueError("请先粘贴 API Key 后再检测模型。")

    raw_items: list[tuple[str, dict[str, Any]]] = []
    primary_err: Exception | None = None
    try:
        doc = _http_get_json(_build_models_url(base_url), api_key, timeout_s=20.0)
        seq = (doc.get("data") if isinstance(doc.get("data"), list) else doc.get("models") if isinstance(doc.get("models"), list) else []) if isinstance(doc, dict) else (doc if isinstance(doc, list) else [])
        for item in seq:
            if isinstance(item, str) and item.strip():
                raw_items.append((item.strip(), {}))
            elif isinstance(item, dict) and (mid := str(item.get("id") or item.get("name") or "").strip()):
                raw_items.append((mid, item))
    except Exception as exc:  # noqa: BLE001
        primary_err = exc

    if not raw_items and _is_local_url(base_url):
        try:
            ollama_doc = _http_get_json(f"{parsed.scheme}://{parsed.netloc}/api/tags", api_key, timeout_s=10.0)
            for item in (ollama_doc.get("models") or []) if isinstance(ollama_doc, dict) else ():
                if isinstance(item, dict) and (mid := str(item.get("name") or item.get("model") or "").strip()):
                    raw_items.append((mid, item))
        except Exception:  # noqa: BLE001
            pass

    if not raw_items:
        if primary_err is not None:
            raise RuntimeError(str(primary_err)) from primary_err
        raise RuntimeError("接口连接成功，但未返回任何模型，请在下方选择「手动输入模型名」。")

    is_gemini = "generativelanguage.googleapis.com" in base_url.lower()
    seen: set[str] = set()
    all_parsed = []
    for raw_id, meta in raw_items:
        mid = raw_id[7:] if (is_gemini and raw_id.startswith("models/")) else raw_id
        if mid and mid not in seen:
            seen.add(mid)
            all_parsed.append(inspect_model_capabilities(mid, base_url=base_url, raw_meta=meta))

    chat_models = [m for m in all_parsed if not _is_non_chat_model(m["id"])]
    final_models = chat_models or all_parsed
    filtered_out = len(all_parsed) - len(chat_models) if chat_models else 0
    cur_model = rt["model"]
    prio_toks = ("deepseek", "gemini-2.5", "gemini-3", "gpt-5", "gpt-4o", "o3", "o4", "qwen3", "qwen-plus", "claude", "glm-4")
    final_models.sort(key=lambda m: (0 if (cur_model and m["id"] == cur_model) else 1, 0 if any(t in m["id"].lower() for t in prio_toks) else 1, m["id"].lower()))
    thinking_count = sum(1 for m in final_models if m["thinking_mode"] != "none")
    cur_caps = next((m for m in final_models if m["id"] == cur_model), None) or (final_models[0] if final_models else inspect_model_capabilities(cur_model, base_url=base_url))
    filt_note = f"（已自动过滤 {filtered_out} 个非对话模型）" if filtered_out else ""
    return {
        "ok": True, "base_url": base_url, "models": final_models, "total": len(final_models),
        "filtered_out": filtered_out, "thinking_count": thinking_count, "current_model": cur_model,
        "current_capabilities": cur_caps, "detail": f"检测到 {len(final_models)} 个可用模型（其中 {thinking_count} 个支持思考）{filt_note}",
    }


def chat_completion(
    messages: list[dict[str, Any]], *, temperature: float = 0.3, max_tokens: int = 4096,
    timeout_s: float = 120.0, override: dict[str, Any] | None = None,
    allow_reasoning_only: bool = False, reasoning_effort: str | None = None,
) -> dict[str, Any]:
    rt = _resolve_runtime(override)
    base_url, model, api_key = rt["base_url"], rt["model"], rt["api_key"]
    eff_effort = _normalize_effort(reasoning_effort if reasoning_effort is not None else rt["reasoning_effort"])
    if not base_url or not model:
        raise RuntimeError("尚未配置 AI 模型 Base URL 或模型名，请先在侧边栏「设置 → AI 模型接口」中完成配置。")
    if not api_key and not rt["key_optional"]:
        raise RuntimeError("尚未配置 API Key，请先在侧边栏「设置 → AI 模型接口」中填入密钥。")

    url = _build_chat_url(base_url)
    base_payload = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max(max_tokens, 4096) if eff_effort in ("medium", "high") else max_tokens}
    extra_reasoning = build_reasoning_params(model, base_url, eff_effort)
    headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "BattlePanel-v2/1.0", "Authorization": f"Bearer {api_key or 'EMPTY'}"}

    def _do_post(body_obj: dict[str, Any]) -> str:
        req = urllib.request.Request(url, data=json.dumps(body_obj, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return resp.read().decode("utf-8", errors="replace")

    t0 = time.perf_counter()
    try:
        raw_txt = _do_post({**base_payload, **extra_reasoning})
    except urllib.error.HTTPError as exc:
        eb = _read_http_err(exc)
        if extra_reasoning and exc.code in (400, 422) and any(h in eb.lower() for h in _REASONING_ERR_HINTS):
            try:
                raw_txt = _do_post(base_payload)
            except urllib.error.HTTPError as e2:
                raise RuntimeError(f"模型接口返回 HTTP {e2.code}：{_read_http_err(e2) or e2.reason}") from e2
            except urllib.error.URLError as e2:
                raise RuntimeError(f"无法连接到 {url}：{e2.reason}") from e2
            except TimeoutError as e2:
                raise RuntimeError(f"模型接口请求超时（>{int(timeout_s)}s），请稍后重试。") from e2
        else:
            code_msg = {
                401: f"API Key 认证失败（HTTP 401）：请核对密钥是否正确。{eb}",
                404: f"接口或模型不存在（HTTP 404）：请检查 Base URL 与模型名 `{model}`。{eb}",
                429: f"接口触发限流或余额不足（HTTP 429）。{eb}",
            }.get(exc.code, f"模型接口返回 HTTP {exc.code}：{eb or exc.reason}")
            raise RuntimeError(code_msg) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接到 {url}：{exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError(f"模型接口请求超时（>{int(timeout_s)}s），请稍后重试。") from exc

    elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
    try:
        data = json.loads(raw_txt)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"模型返回非 JSON 响应：{raw_txt[:200]}") from exc

    choices, content, reasoning_content = data.get("choices") or [], "", ""
    if choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        raw_c = msg.get("content")
        content = "".join(str(p.get("text") or "") for p in raw_c if isinstance(p, dict)).strip() if isinstance(raw_c, list) else str(raw_c or "").strip()
        reasoning_content = str(msg.get("reasoning_content") or "").strip()
    if not content and not (allow_reasoning_only and reasoning_content):
        raise RuntimeError("模型返回空内容，请检查模型名称或配额。")
    return {"ok": True, "content": content, "reasoning_content": reasoning_content, "model": str(data.get("model") or model), "usage": data.get("usage") or {}, "latency_ms": elapsed_ms}


def test_connection(override: dict[str, Any] | None = None) -> dict[str, Any]:
    rt = _resolve_runtime(override)
    caps, is_r = inspect_model_capabilities(rt["model"], base_url=rt["base_url"]), _is_reasoning_model(rt["model"])
    res = chat_completion([{"role": "user", "content": "请仅回复 OK"}], temperature=0.0, max_tokens=256 if is_r else 16, timeout_s=45.0, override=override, allow_reasoning_only=is_r)
    reply_txt = (res.get("content") or res.get("reasoning_content") or "").strip()
    has_r = bool(res.get("reasoning_content"))
    return {
        "ok": True, "model": res["model"], "latency_ms": res["latency_ms"], "reply": reply_txt[:40],
        "has_reasoning": has_r, "capabilities": caps,
        "detail": f"连接成功 · {res['model']} · {res['latency_ms']}ms{' · 实测输出思考过程' if has_r else ''}",
    }


def _validate_image_data_url(image_data_url: str) -> str:
    url = str(image_data_url or "").strip()
    if not url:
        return ""
    if url.startswith("data:"):
        if not url.lower().startswith("data:image/"):
            raise ValueError("仅支持图片格式的 Data URL（data:image/...）。")
        if (comma := url.find(",")) == -1:
            raise ValueError("图片 Data URL 格式无效。")
        b64_part = url[comma + 1 :].strip()
        if (len(b64_part) * 3) // 4 > _MAX_IMAGE_BYTES + 4096:
            raise ValueError("图片体积超过 6MB 上限，请压缩或裁剪后重试。")
        try:
            raw_bytes = base64.b64decode(b64_part, validate=False)
        except Exception as exc:  # noqa: BLE001
            raise ValueError("图片 Base64 数据无效。") from exc
        if len(raw_bytes) > _MAX_IMAGE_BYTES:
            raise ValueError("图片体积超过 6MB 上限，请压缩或裁剪后重试。")
        return url
    parsed = urlparse(url)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return url
    raise ValueError("图片地址必须是 data:image/... 或合法 http(s) URL。")


def recognize_stocks_and_ledger(body: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ValueError("识别参数必须是 JSON 对象。")
    text = str(body.get("text") or "").strip()
    image_data_url = _validate_image_data_url(str(body.get("image_data_url") or ""))
    mode = str(body.get("mode") or "auto").strip().lower()
    if not text and not image_data_url:
        raise ValueError("请先提供待识别的文本、表格或截图。")
    rt = _resolve_runtime()
    if not rt["base_url"] or not rt["model"] or (not rt["api_key"] and not rt["key_optional"]):
        raise ValueError("尚未配置 AI 模型接口或 API Key，请先在「设置 → AI 模型接口」中完成配置，或改用「复制外部 AI 契约提示词」交由 Workbuddy / Cursor / Claude 识图写入。")

    sys_prompt = (
        "你是专业的 A 股券商持仓/交割单与股票清单结构化提取器。\n请严格仅输出一个 JSON 对象，不要包含任何多余解释，格式如下：\n"
        '{"stocks": [{"code": "603175.SH", "name": "超颖电子"}], '
        '"positions": [{"code": "603175.SH", "name": "超颖电子", "qty": 1000, "cost_price": 42.5}], '
        '"trades": [{"date": "20261214", "time": "09:35", "code": "603175.SH", "name": "超颖电子", "side": "BUY", "price": 42.5, "qty": 1000, "amount": 42500.0}]}\n'
        "硬规则：\n1. 仅提取真实出现的股票/ETF，严禁凭空编造代码或成交记录；\n"
        "2. 剔除国债逆回购（888880/204*/1318*）以及银证转账、利息归本、红利税等非成交行；\n"
        "3. date 统一为 YYYYMMDD，time 统一为 HH:MM（缺失写空串），side 只能为 BUY 或 SELL，qty 为正整数；\n"
        "4. 若未包含持仓或交割信息，对应数组返回空数组 []。"
    )
    user_inst = f"识别模式：{mode}。\n请提取其中全部 A 股/ETF 标的（stocks）、持仓（positions）与交割记录（trades），仅输出严格 JSON。" + (f"\n\n【附加文本/表格】\n{text}" if text else "")
    user_content: Any = [{"type": "text", "text": user_inst}, {"type": "image_url", "image_url": {"url": image_data_url}}] if image_data_url else user_inst
    try:
        res = chat_completion([{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_content}], temperature=0.1, max_tokens=4096, timeout_s=90.0)
    except RuntimeError as exc:
        msg = str(exc)
        if image_data_url and any(h in msg.lower() for h in _VISION_ERR_HINTS):
            raise ValueError(f"当前配置的模型（{rt['model']}）不支持图片识别，请在「设置 → AI 模型接口」中切换视觉模型（如 gpt-4o-mini / gemini-2.5-flash / qwen-vl-plus），或改用「复制外部 AI 契约提示词」交由 Workbuddy / Cursor / Claude 识图写入。") from exc
        raise ValueError(msg) from exc

    raw_reply = str(res.get("content") or "")
    json_objs = stock_extract._extract_json_objects(raw_reply)
    cat = stock_extract.load_stock_catalog()
    stocks, trades, seen_c6, seen_tid, pos_by_c6 = [], [], set(), set(), {}

    def _add_stock(item: dict[str, Any]) -> None:
        c6 = str(item.get("code6") or "")
        if c6 and c6 not in seen_c6 and not stock_extract.is_repo_code(c6):
            seen_c6.add(c6)
            stocks.append({"code": str(item.get("code") or ""), "code6": c6, "name": str(item.get("name") or "")})

    for obj in json_objs:
        for s in obj.get("stocks") if isinstance(obj.get("stocks"), list) else ():
            stk = stock_extract.resolve_stock_item(s, None, catalog=cat, require_in_catalog=True) if isinstance(s, str) else (
                stock_extract.resolve_stock_item(s.get("code") or s.get("ts_code") or s.get("code6"), s.get("name"), catalog=cat, require_in_catalog=True) if isinstance(s, dict) else None
            )
            if stk:
                _add_stock(stk)
        for p in obj.get("positions") if isinstance(obj.get("positions"), list) else ():
            if np := stock_extract._normalize_position_dict(p, cat, require_in_catalog=True):
                pos_by_c6[np["code6"]] = np
                _add_stock(np)
        for t in obj.get("trades") if isinstance(obj.get("trades"), list) else ():
            if (nt := stock_extract._normalize_trade_dict(t, cat, require_in_catalog=True)) and nt["trade_id"] not in seen_tid:
                seen_tid.add(nt["trade_id"])
                trades.append(nt)
                _add_stock(nt)

    if not json_objs and raw_reply.strip():
        for stk in stock_extract.extract_stocks_from_text(raw_reply):
            if not cat["code_to_name"] or stk["code6"] in cat["code_to_name"]:
                _add_stock(stk)
    return {"ok": True, "stocks": stocks, "positions": list(pos_by_c6.values()), "trades": trades, "model": res["model"], "latency_ms": res["latency_ms"]}
