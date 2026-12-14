# -*- coding: utf-8 -*-
"""核心通用 AI 模型网关（OpenAI 兼容 · 本机 DPAPI 加密落盘 · 供复盘/快讯/个股问 AI 共用）。

存储位置：`<OUT_DIR>/state/ai_settings.json`（默认 `data/panel_v2/state/ai_settings.json`，
绝不写生产 `data/panel/`；支持 `PANEL_V2_OUT_DIR` 测试隔离）。
"""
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
    {"id": "auto", "label": "默认"},
    {"id": "off", "label": "关闭"},
    {"id": "low", "label": "轻度"},
    {"id": "medium", "label": "标准"},
    {"id": "high", "label": "深度"},
]
_NON_CHAT_MODEL_TOKENS = (
    "embedding",
    "rerank",
    "whisper",
    "tts",
    "dall-e",
    "flux",
    "sdxl",
    "stable-diffusion",
    "moderation",
    "transcribe",
    "speech",
    "bge-",
    "jina-embeddings",
    "text-embedding",
    "imagen",
    "veo",
    "realtime-audio",
)
_REASONING_ERR_HINTS = (
    "reasoning_effort",
    "enable_thinking",
    "thinking_budget",
    "thinking",
    "unknown",
    "extra_forbidden",
    "unsupported",
    "unrecognized",
    "invalid_request_error",
)
_MAX_IMAGE_BYTES = 6 * 1024 * 1024
_VISION_ERR_HINTS = (
    "image",
    "vision",
    "multimodal",
    "image_url",
    "unknown variant",
    "unsupported",
    "does not support",
    "not support",
    "invalid_request_error",
    "expected a string",
    "http 400",
    "http 422",
)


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


def inspect_model_capabilities(
    model: str,
    *,
    base_url: str = "",
    raw_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """识别单个模型的思考能力、可用思考档位与识图能力（面向小白直观展示）。"""
    mid = str(model or "").strip()
    ml = mid.lower()
    meta = raw_meta if isinstance(raw_meta, dict) else {}

    # 1) 从接口元数据直接探知思考与视觉能力（如 OpenRouter / 部分中转站）
    sup_params = meta.get("supported_parameters")
    meta_has_reasoning = False
    if isinstance(sup_params, list):
        p_set = {str(x).strip().lower() for x in sup_params}
        if p_set & {"reasoning", "reasoning_effort", "include_reasoning", "thinking", "enable_thinking"}:
            meta_has_reasoning = True
    caps_obj = meta.get("capabilities")
    if isinstance(caps_obj, dict) and (caps_obj.get("thinking") or caps_obj.get("reasoning")):
        meta_has_reasoning = True

    # 2) 按模型家族分类思考模式
    effort_tokens = (
        "o1", "o3", "o4", "gpt-5",
        "gemini-2.5", "gemini-3", "gemini-4",
        "claude-3-7", "claude-3.7", "claude-sonnet-4", "claude-opus-4",
        "grok-3-mini", "grok-4",
    )
    toggle_tokens = (
        "qwen3", "qwen-plus", "qwen-max", "qwen-turbo",
        "glm-4.5", "glm-4.6", "glm-4.7", "glm-z1",
        "doubao-seed", "doubao-1-5-thinking", "doubao-1.5-thinking",
        "kimi-k2-thinking", "deepseek-v3.1", "deepseek-v3.2", "hunyuan-t1",
    )
    fixed_tokens = ("deepseek-reasoner", "deepseek-r1", "-r1", "/r1", "qwq", "marco-o1", "thinking")

    no_off_effort = any(tok in ml for tok in ("gemini-2.5-pro", "o1", "o3", "o4"))

    if any(tok in ml for tok in effort_tokens) or meta_has_reasoning:
        thinking_mode = "effort"
        thinking_levels = ["auto", "low", "medium", "high"] if no_off_effort else ["auto", "off", "low", "medium", "high"]
        thinking_label = "🧠 可调思考"
        thinking_hint = (
            "支持按档位调节思考强度（该模型不可完全关闭思考；盘中速问建议选轻度，深度分析选标准/深度）。"
            if no_off_effort
            else "支持自由调节思考强度（盘中速问建议选关闭/轻度，复盘与深度分析选标准/深度）。"
        )
    elif any(tok in ml for tok in toggle_tokens):
        thinking_mode = "toggle"
        thinking_levels = ["auto", "off", "low", "medium", "high"]
        thinking_label = "🧠 可开关思考"
        thinking_hint = "支持开启/关闭深度思考（盘中速问建议关闭，复杂分析可开标准/深度）。"
    elif any(tok in ml for tok in fixed_tokens):
        thinking_mode = "fixed"
        thinking_levels = ["auto"]
        thinking_label = "🧠 固定深度思考"
        thinking_hint = "该模型内置固定深度思考，开箱即推理，无需手动调档。"
    else:
        thinking_mode = "none"
        thinking_levels = ["auto"]
        thinking_label = "⚡ 标准快答"
        thinking_hint = "常规快速对话模型，响应快、无独立思考强度档位。"

    vision_tokens = (
        "gpt-4o", "gpt-5", "gemini-2", "gemini-3", "gemini-4",
        "claude-3", "claude-4", "-vl", "vision", "glm-4v", "qwen-vl", "pixtral", "llava",
    )
    meta_vision = False
    arch = meta.get("architecture")
    if isinstance(arch, dict):
        mod = str(arch.get("modality") or "").lower()
        in_mods = arch.get("input_modalities")
        if "image" in mod or (isinstance(in_mods, list) and "image" in [str(x).lower() for x in in_mods]):
            meta_vision = True
    if isinstance(caps_obj, dict) and caps_obj.get("vision"):
        meta_vision = True
    vision = meta_vision or any(tok in ml for tok in vision_tokens)

    return {
        "id": mid,
        "thinking_mode": thinking_mode,
        "thinking_levels": thinking_levels,
        "thinking_label": thinking_label,
        "thinking_hint": thinking_hint,
        "vision": bool(vision),
    }


def build_reasoning_params(model: str, base_url: str, reasoning_effort: str) -> dict[str, Any]:
    """按模型与服务商安全构造思考强度参数（不支持时返回空 dict 防 HTTP 400）。"""
    eff = _normalize_effort(reasoning_effort)
    if eff == "auto":
        return {}
    caps = inspect_model_capabilities(model, base_url=base_url)
    mode = caps["thinking_mode"]
    if mode in ("none", "fixed"):
        return {}
    if mode == "effort":
        if eff == "off":
            return {"reasoning_effort": "none"} if "off" in caps["thinking_levels"] else {"reasoning_effort": "low"}
        return {"reasoning_effort": eff}
    if mode == "toggle":
        if eff == "off":
            return {"enable_thinking": False}
        out: dict[str, Any] = {"enable_thinking": True}
        if "dashscope" in str(base_url or "").lower():
            out["thinking_budget"] = {"low": 1024, "medium": 4096, "high": 12288}[eff]
        return out
    return {}

PROVIDER_PRESETS: list[dict[str, Any]] = [
    {
        "id": "deepseek",
        "label": "DeepSeek（推荐）",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "key_optional": False,
    },
    {
        "id": "siliconflow",
        "label": "硅基流动 SiliconFlow",
        "base_url": "https://api.siliconflow.cn/v1",
        "default_model": "deepseek-ai/DeepSeek-V3",
        "key_optional": False,
    },
    {
        "id": "dashscope",
        "label": "通义千问 / 阿里云百炼",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen-plus",
        "key_optional": False,
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "key_optional": False,
    },
    {
        "id": "gemini",
        "label": "Google Gemini（OpenAI 兼容）",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.5-flash",
        "key_optional": False,
    },
    {
        "id": "local",
        "label": "本地 Ollama / Workbuddy 网关",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen2.5:14b",
        "key_optional": True,
    },
    {
        "id": "custom",
        "label": "自定义 OpenAI 兼容接口",
        "base_url": "",
        "default_model": "",
        "key_optional": False,
    },
]

_PRESET_MAP: dict[str, dict[str, Any]] = {p["id"]: p for p in PROVIDER_PRESETS}


def _settings_path() -> Path:
    env_out = os.environ.get("PANEL_V2_OUT_DIR")
    out_dir = Path(env_out).expanduser().resolve() if env_out else paths.OUT_DIR
    return out_dir / "state" / "ai_settings.json"


# ---------------------------------------------------------------- Windows DPAPI 加解密
class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(raw: bytes) -> bytes | None:
    if os.name != "nt":
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = _DATA_BLOB(len(raw), buf)
        out_blob = _DATA_BLOB()
        if not crypt32.CryptProtectData(
            ctypes.byref(in_blob), None, None, None, None, 0x01, ctypes.byref(out_blob)
        ):
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:  # noqa: BLE001
        return None


def _dpapi_unprotect(enc: bytes) -> bytes | None:
    if os.name != "nt":
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(enc, len(enc))
        in_blob = _DATA_BLOB(len(enc), buf)
        out_blob = _DATA_BLOB()
        if not crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, None, None, None, 0x01, ctypes.byref(out_blob)
        ):
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:  # noqa: BLE001
        return None


def _encrypt_secret(secret: str) -> str:
    if not secret:
        return ""
    raw = secret.encode("utf-8")
    prot = _dpapi_protect(raw)
    if prot is not None:
        return "dpapi:" + base64.b64encode(prot).decode("ascii")
    return "b64:" + base64.b64encode(raw).decode("ascii")


def _decrypt_secret(token: str) -> str:
    s = str(token or "").strip()
    if not s:
        return ""
    try:
        if s.startswith("dpapi:"):
            dec = _dpapi_unprotect(base64.b64decode(s[6:]))
            return dec.decode("utf-8") if dec is not None else ""
        if s.startswith("b64:"):
            return base64.b64decode(s[4:]).decode("utf-8")
        return s
    except Exception:  # noqa: BLE001
        return ""


def _mask_key(secret: str) -> str:
    s = str(secret or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return s[:2] + "••••"
    return s[:4] + "••••" + s[-4:]


def _is_local_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
        return host in ("127.0.0.1", "localhost", "::1")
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
    raw = _load_raw()
    ov = override if isinstance(override, dict) else {}
    provider = str(ov.get("provider") or raw.get("provider") or "deepseek").strip().lower()
    preset = _PRESET_MAP.get(provider) or _PRESET_MAP["deepseek"]
    base_url = _normalize_base_url(
        str(ov.get("base_url") if ov.get("base_url") is not None else (raw.get("base_url") or preset["base_url"]))
    )
    model = str(
        ov.get("model") if ov.get("model") is not None else (raw.get("model") or preset["default_model"])
    ).strip()
    reasoning_effort = _normalize_effort(
        ov.get("reasoning_effort") if ov.get("reasoning_effort") is not None else raw.get("reasoning_effort")
    )
    if ov.get("api_key"):
        api_key = str(ov["api_key"]).strip()
    else:
        api_key = _decrypt_secret(str(raw.get("api_key_enc") or ""))
    key_optional = bool(preset.get("key_optional")) or _is_local_url(base_url)
    return {
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "reasoning_effort": reasoning_effort,
        "api_key": api_key,
        "key_optional": key_optional,
        "updated_at": str(raw.get("updated_at") or ""),
    }


def get_public_config() -> dict[str, Any]:
    """返回前端展示用配置（绝不暴露明文 api_key）。"""
    rt = _resolve_runtime()
    has_key = bool(rt["api_key"])
    configured = bool(rt["base_url"] and rt["model"] and (has_key or rt["key_optional"]))
    return {
        "ok": True,
        "configured": configured,
        "provider": rt["provider"],
        "base_url": rt["base_url"],
        "model": rt["model"],
        "reasoning_effort": rt["reasoning_effort"],
        "reasoning_efforts": REASONING_EFFORT_OPTIONS,
        "model_capabilities": inspect_model_capabilities(rt["model"], base_url=rt["base_url"]),
        "has_key": has_key,
        "key_optional": rt["key_optional"],
        "key_masked": _mask_key(rt["api_key"]),
        "updated_at": rt["updated_at"],
        "presets": PROVIDER_PRESETS,
    }


def save_config(body: dict[str, Any]) -> dict[str, Any]:
    """保存全局 AI 接口配置（支持仅改模型/URL/思考强度时保留原加密 Key，或 clear_key 清除）。"""
    if not isinstance(body, dict):
        raise ValueError("配置参数必须是 JSON 对象")
    raw = _load_raw()
    provider = str(body.get("provider") or raw.get("provider") or "deepseek").strip().lower()
    preset = _PRESET_MAP.get(provider) or _PRESET_MAP["custom"]
    base_url = _normalize_base_url(
        str(body.get("base_url") if body.get("base_url") is not None else (raw.get("base_url") or preset["base_url"]))
    )
    model = str(
        body.get("model") if body.get("model") is not None else (raw.get("model") or preset["default_model"])
    ).strip()
    reasoning_effort = _normalize_effort(
        body.get("reasoning_effort") if body.get("reasoning_effort") is not None else raw.get("reasoning_effort")
    )

    if base_url:
        parsed = urlparse(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Base URL 必须以 http:// 或 https:// 开头且含合法主机名")

    clear_key = bool(body.get("clear_key"))
    new_key = str(body.get("api_key") or "").strip()
    if clear_key:
        enc_key = ""
    elif new_key:
        enc_key = _encrypt_secret(new_key)
    else:
        enc_key = str(raw.get("api_key_enc") or "")

    doc = {
        "schema_version": "1.0.0",
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "reasoning_effort": reasoning_effort,
        "api_key_enc": enc_key,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    _write_raw(doc)
    return get_public_config()


def _build_chat_url(base_url: str) -> str:
    b = _normalize_base_url(base_url)
    return b + "/chat/completions"


def _build_models_url(base_url: str) -> str:
    b = _normalize_base_url(base_url)
    return b + "/models"


def _http_get_json(url: str, api_key: str, timeout_s: float = 20.0) -> Any:
    headers = {
        "Accept": "application/json",
        "User-Agent": "BattlePanel-v2/1.0",
        "Authorization": f"Bearer {api_key or 'EMPTY'}",
    }
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw_txt = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:  # noqa: BLE001
            pass
        if exc.code == 401:
            raise RuntimeError(f"API Key 认证失败（HTTP 401）：请核对密钥是否正确。{err_body}") from exc
        if exc.code == 404:
            raise RuntimeError(f"该接口未开放模型列表端点（HTTP 404）：可选择「手动输入模型名」。{err_body}") from exc
        raise RuntimeError(f"获取模型列表返回 HTTP {exc.code}：{err_body or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接到 {url}：{exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError(f"获取模型列表超时（>{int(timeout_s)}s），请检查网络或代理。") from exc
    try:
        return json.loads(raw_txt)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"模型列表返回非 JSON 响应：{raw_txt[:200]}") from exc


def _is_non_chat_model(model_id: str) -> bool:
    ml = model_id.lower()
    return any(tok in ml for tok in _NON_CHAT_MODEL_TOKENS)


def detect_models(override: dict[str, Any] | None = None) -> dict[str, Any]:
    """根据用户填写的 Base URL 与 API Key 检测并读取可用对话模型及思考/识图能力。"""
    rt = _resolve_runtime(override)
    base_url = rt["base_url"]
    api_key = rt["api_key"]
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
        seq = doc.get("data") if isinstance(doc, dict) and isinstance(doc.get("data"), list) else (
            doc.get("models") if isinstance(doc, dict) and isinstance(doc.get("models"), list) else (
                doc if isinstance(doc, list) else []
            )
        )
        for item in seq:
            if isinstance(item, str) and item.strip():
                raw_items.append((item.strip(), {}))
            elif isinstance(item, dict):
                mid = str(item.get("id") or item.get("name") or "").strip()
                if mid:
                    raw_items.append((mid, item))
    except Exception as exc:  # noqa: BLE001
        primary_err = exc

    # 本地 Ollama 兼容兜底：若 /v1/models 失败或为空，尝试 /api/tags
    if not raw_items and _is_local_url(base_url):
        try:
            origin = f"{parsed.scheme}://{parsed.netloc}"
            ollama_doc = _http_get_json(origin + "/api/tags", api_key, timeout_s=10.0)
            for item in (ollama_doc.get("models") or []) if isinstance(ollama_doc, dict) else []:
                if isinstance(item, dict):
                    mid = str(item.get("name") or item.get("model") or "").strip()
                    if mid:
                        raw_items.append((mid, item))
        except Exception:  # noqa: BLE001
            pass

    if not raw_items:
        if primary_err is not None:
            raise RuntimeError(str(primary_err)) from primary_err
        raise RuntimeError("接口连接成功，但未返回任何模型，请在下方选择「手动输入模型名」。")

    is_gemini = "generativelanguage.googleapis.com" in base_url.lower()
    seen: set[str] = set()
    all_parsed: list[dict[str, Any]] = []
    for raw_id, meta in raw_items:
        mid = raw_id[7:] if (is_gemini and raw_id.startswith("models/")) else raw_id
        if not mid or mid in seen:
            continue
        seen.add(mid)
        all_parsed.append(inspect_model_capabilities(mid, base_url=base_url, raw_meta=meta))

    chat_models = [m for m in all_parsed if not _is_non_chat_model(m["id"])]
    filtered_out = len(all_parsed) - len(chat_models)
    final_models = chat_models if chat_models else all_parsed
    if not chat_models:
        filtered_out = 0

    cur_model = rt["model"]
    priority_tokens = ("deepseek", "gemini-2.5", "gemini-3", "gpt-5", "gpt-4o", "o3", "o4", "qwen3", "qwen-plus", "claude", "glm-4")

    def _sort_key(m: dict[str, Any]) -> tuple[int, int, str]:
        mid = m["id"]
        ml = mid.lower()
        is_cur = 0 if (cur_model and mid == cur_model) else 1
        prio = 0 if any(tok in ml for tok in priority_tokens) else 1
        return (is_cur, prio, ml)

    final_models.sort(key=_sort_key)
    thinking_count = sum(1 for m in final_models if m["thinking_mode"] != "none")
    cur_caps = next((m for m in final_models if m["id"] == cur_model), None) or (
        final_models[0] if final_models else inspect_model_capabilities(cur_model, base_url=base_url)
    )
    filt_note = f"（已自动过滤 {filtered_out} 个非对话模型）" if filtered_out else ""
    return {
        "ok": True,
        "base_url": base_url,
        "models": final_models,
        "total": len(final_models),
        "filtered_out": filtered_out,
        "thinking_count": thinking_count,
        "current_model": cur_model,
        "current_capabilities": cur_caps,
        "detail": f"检测到 {len(final_models)} 个可用模型（其中 {thinking_count} 个支持思考）{filt_note}",
    }


def chat_completion(
    messages: list[dict[str, Any]],
    *,
    temperature: float = 0.3,
    max_tokens: int = 4096,
    timeout_s: float = 120.0,
    override: dict[str, Any] | None = None,
    allow_reasoning_only: bool = False,
    reasoning_effort: str | None = None,
) -> dict[str, Any]:
    """统一 OpenAI 兼容 chat/completions 调用器（复盘 / 快讯 / 个股问 AI / 多模态识图共用）。

    `messages` 支持纯文本 `content: str` 或多模态 `content: list[dict]`（如 `text` + `image_url`）。
    """
    rt = _resolve_runtime(override)
    base_url = rt["base_url"]
    model = rt["model"]
    api_key = rt["api_key"]
    eff_effort = _normalize_effort(reasoning_effort if reasoning_effort is not None else rt["reasoning_effort"])

    if not base_url or not model:
        raise RuntimeError("尚未配置 AI 模型 Base URL 或模型名，请先在侧边栏「设置 → AI 模型接口」中完成配置。")
    if not api_key and not rt["key_optional"]:
        raise RuntimeError("尚未配置 API Key，请先在侧边栏「设置 → AI 模型接口」中填入密钥。")

    url = _build_chat_url(base_url)
    eff_max_tokens = max(max_tokens, 4096) if eff_effort in ("medium", "high") else max_tokens
    base_payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": eff_max_tokens,
    }
    extra_reasoning = build_reasoning_params(model, base_url, eff_effort)
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "BattlePanel-v2/1.0",
    }
    bearer = api_key or "EMPTY"
    headers["Authorization"] = f"Bearer {bearer}"

    def _do_post(body_obj: dict[str, Any]) -> str:
        req = urllib.request.Request(
            url,
            data=json.dumps(body_obj, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return resp.read().decode("utf-8", errors="replace")

    t0 = time.perf_counter()
    payload = dict(base_payload, **extra_reasoning)
    try:
        raw_txt = _do_post(payload)
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:  # noqa: BLE001
            pass
        # 若上游中转站不识别思考参数，自动剥离重试一次（保障 0 报错）
        if extra_reasoning and exc.code in (400, 422) and any(h in err_body.lower() for h in _REASONING_ERR_HINTS):
            try:
                raw_txt = _do_post(base_payload)
            except urllib.error.HTTPError as exc2:
                err_body2 = ""
                try:
                    err_body2 = exc2.read().decode("utf-8", errors="replace")[:300]
                except Exception:  # noqa: BLE001
                    pass
                raise RuntimeError(f"模型接口返回 HTTP {exc2.code}：{err_body2 or exc2.reason}") from exc2
            except urllib.error.URLError as exc2:
                raise RuntimeError(f"无法连接到 {url}：{exc2.reason}") from exc2
            except TimeoutError as exc2:
                raise RuntimeError(f"模型接口请求超时（>{int(timeout_s)}s），请稍后重试。") from exc2
        else:
            if exc.code == 401:
                raise RuntimeError(f"API Key 认证失败（HTTP 401）：请核对密钥是否正确。{err_body}") from exc
            if exc.code == 404:
                raise RuntimeError(f"接口或模型不存在（HTTP 404）：请检查 Base URL 与模型名 `{model}`。{err_body}") from exc
            if exc.code == 429:
                raise RuntimeError(f"接口触发限流或余额不足（HTTP 429）。{err_body}") from exc
            raise RuntimeError(f"模型接口返回 HTTP {exc.code}：{err_body or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"无法连接到 {url}：{exc.reason}") from exc
    except TimeoutError as exc:
        raise RuntimeError(f"模型接口请求超时（>{int(timeout_s)}s），请稍后重试。") from exc

    elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
    try:
        data = json.loads(raw_txt)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"模型返回非 JSON 响应：{raw_txt[:200]}") from exc

    choices = data.get("choices") or []
    content = ""
    reasoning_content = ""
    if choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        raw_c = msg.get("content")
        if isinstance(raw_c, list):
            parts = [str(p.get("text") or "") for p in raw_c if isinstance(p, dict)]
            content = "".join(parts).strip()
        else:
            content = str(raw_c or "").strip()
        reasoning_content = str(msg.get("reasoning_content") or "").strip()

    if not content and not (allow_reasoning_only and reasoning_content):
        raise RuntimeError("模型返回空内容，请检查模型名称或配额。")

    return {
        "ok": True,
        "content": content,
        "reasoning_content": reasoning_content,
        "model": str(data.get("model") or model),
        "usage": data.get("usage") or {},
        "latency_ms": elapsed_ms,
    }


def test_connection(override: dict[str, Any] | None = None) -> dict[str, Any]:
    """轻量探活，验证当前侧边栏配置或表单值是否可用（兼容推理模型与思考强度）。"""
    rt = _resolve_runtime(override)
    caps = inspect_model_capabilities(rt["model"], base_url=rt["base_url"])
    is_reasoning = _is_reasoning_model(rt["model"])
    res = chat_completion(
        [{"role": "user", "content": "请仅回复 OK"}],
        temperature=0.0,
        max_tokens=256 if is_reasoning else 16,
        timeout_s=45.0,
        override=override,
        allow_reasoning_only=is_reasoning,
    )
    reply_txt = (res.get("content") or res.get("reasoning_content") or "").strip()
    has_reasoning = bool(res.get("reasoning_content"))
    think_note = " · 实测输出思考过程" if has_reasoning else ""
    return {
        "ok": True,
        "model": res["model"],
        "latency_ms": res["latency_ms"],
        "reply": reply_txt[:40],
        "has_reasoning": has_reasoning,
        "capabilities": caps,
        "detail": f"连接成功 · {res['model']} · {res['latency_ms']}ms{think_note}",
    }


def _validate_image_data_url(image_data_url: str) -> str:
    url = str(image_data_url or "").strip()
    if not url:
        return ""
    if url.startswith("data:"):
        if not url.lower().startswith("data:image/"):
            raise ValueError("仅支持图片格式的 Data URL（data:image/...）。")
        comma = url.find(",")
        if comma == -1:
            raise ValueError("图片 Data URL 格式无效。")
        b64_part = url[comma + 1 :].strip()
        # 粗估 + 精确校验均不得超过 6MB
        est_bytes = (len(b64_part) * 3) // 4
        if est_bytes > _MAX_IMAGE_BYTES + 4096:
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
    """调用当前配置模型识别文本/截图中的股票列表、实盘持仓与交割单，并经 `stock_extract` 校验防幻觉。"""
    if not isinstance(body, dict):
        raise ValueError("识别参数必须是 JSON 对象。")

    text = str(body.get("text") or "").strip()
    image_data_url = _validate_image_data_url(str(body.get("image_data_url") or ""))
    mode = str(body.get("mode") or "auto").strip().lower()

    if not text and not image_data_url:
        raise ValueError("请先提供待识别的文本、表格或截图。")

    rt = _resolve_runtime()
    if not rt["base_url"] or not rt["model"] or (not rt["api_key"] and not rt["key_optional"]):
        raise ValueError(
            "尚未配置 AI 模型接口或 API Key，请先在「设置 → AI 模型接口」中完成配置，"
            "或改用「复制外部 AI 契约提示词」交由 Workbuddy / Cursor / Claude 识图写入。"
        )

    sys_prompt = (
        "你是专业的 A 股券商持仓/交割单与股票清单结构化提取器。\n"
        "请严格仅输出一个 JSON 对象，不要包含任何多余解释，格式如下：\n"
        '{"stocks": [{"code": "603175.SH", "name": "超颖电子"}], '
        '"positions": [{"code": "603175.SH", "name": "超颖电子", "qty": 1000, "cost_price": 42.5}], '
        '"trades": [{"date": "20261214", "time": "09:35", "code": "603175.SH", "name": "超颖电子", '
        '"side": "BUY", "price": 42.5, "qty": 1000, "amount": 42500.0}]}\n'
        "硬规则：\n"
        "1. 仅提取真实出现的股票/ETF，严禁凭空编造代码或成交记录；\n"
        "2. 剔除国债逆回购（888880/204*/1318*）以及银证转账、利息归本、红利税等非成交行；\n"
        "3. date 统一为 YYYYMMDD，time 统一为 HH:MM（缺失写空串），side 只能为 BUY 或 SELL，qty 为正整数；\n"
        "4. 若未包含持仓或交割信息，对应数组返回空数组 []。"
    )

    user_instruction = f"识别模式：{mode}。\n请提取其中全部 A 股/ETF 标的（stocks）、持仓（positions）与交割记录（trades），仅输出严格 JSON。"
    if text:
        user_instruction += f"\n\n【附加文本/表格】\n{text}"

    if image_data_url:
        user_content: Any = [
            {"type": "text", "text": user_instruction},
            {"type": "image_url", "image_url": {"url": image_data_url}},
        ]
    else:
        user_content = user_instruction

    try:
        res = chat_completion(
            [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_content},
            ],
            temperature=0.1,
            max_tokens=4096,
            timeout_s=90.0,
        )
    except RuntimeError as exc:
        msg = str(exc)
        ml = msg.lower()
        if image_data_url and any(h in ml for h in _VISION_ERR_HINTS):
            raise ValueError(
                f"当前配置的模型（{rt['model']}）不支持图片识别，请在「设置 → AI 模型接口」中切换视觉模型"
                "（如 gpt-4o-mini / gemini-2.5-flash / qwen-vl-plus），"
                "或改用「复制外部 AI 契约提示词」交由 Workbuddy / Cursor / Claude 识图写入。"
            ) from exc
        raise ValueError(msg) from exc

    raw_reply = str(res.get("content") or "")
    json_objs = stock_extract._extract_json_objects(raw_reply)
    cat = stock_extract.load_stock_catalog()

    stocks: list[dict[str, Any]] = []
    positions: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    seen_stock_c6: set[str] = set()
    seen_trade_ids: set[str] = set()
    pos_by_c6: dict[str, dict[str, Any]] = {}

    def _add_stock(item: dict[str, Any]) -> None:
        c6 = str(item.get("code6") or "")
        if not c6 or c6 in seen_stock_c6 or stock_extract.is_repo_code(c6):
            return
        seen_stock_c6.add(c6)
        stocks.append({
            "code": str(item.get("code") or ""),
            "code6": c6,
            "name": str(item.get("name") or ""),
        })

    for obj in json_objs:
        if isinstance(obj.get("stocks"), list):
            for s in obj["stocks"]:
                if isinstance(s, str):
                    stk = stock_extract.resolve_stock_item(s, None, catalog=cat, require_in_catalog=True)
                elif isinstance(s, dict):
                    stk = stock_extract.resolve_stock_item(
                        s.get("code") or s.get("ts_code") or s.get("code6"),
                        s.get("name"),
                        catalog=cat,
                        require_in_catalog=True,
                    )
                else:
                    stk = None
                if stk:
                    _add_stock(stk)
        if isinstance(obj.get("positions"), list):
            for p in obj["positions"]:
                np = stock_extract._normalize_position_dict(p, cat, require_in_catalog=True)
                if np:
                    pos_by_c6[np["code6"]] = np
                    _add_stock(np)
        if isinstance(obj.get("trades"), list):
            for t in obj["trades"]:
                nt = stock_extract._normalize_trade_dict(t, cat, require_in_catalog=True)
                if nt and nt["trade_id"] not in seen_trade_ids:
                    seen_trade_ids.add(nt["trade_id"])
                    trades.append(nt)
                    _add_stock(nt)

    positions = list(pos_by_c6.values())

    # 若模型未按 JSON 输出，则从回复文本兜底按名录校验提取
    if not json_objs and raw_reply.strip():
        for stk in stock_extract.extract_stocks_from_text(raw_reply):
            if not cat["code_to_name"] or stk["code6"] in cat["code_to_name"]:
                _add_stock(stk)

    return {
        "ok": True,
        "stocks": stocks,
        "positions": positions,
        "trades": trades,
        "model": res["model"],
        "latency_ms": res["latency_ms"],
    }
