# -*- coding: utf-8 -*-
"""本地离线 OCR 工具（基于 RapidOCR ONNX，免 AI API Key 识别股票截图文字）。

懒加载线程安全单例：未触发识图时零启动开销；首次调用冷启约 2~3 秒，后续约 0.2~0.5 秒。
"""
from __future__ import annotations

import base64
import io
import re
import threading
from typing import Any, Dict, List, Tuple

_DATA_URL_RE = re.compile(
    r"^data:image/(png|jpe?g|webp|bmp|gif);base64,([A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)
_MAX_IMAGE_BYTES = 6 * 1024 * 1024  # 6 MB
_MIN_SCORE = 0.45

_ENGINE_LOCK = threading.Lock()
_ENGINE: Any = None


def is_available() -> bool:
    """检查本地 RapidOCR / Pillow / NumPy 依赖是否就绪。"""
    try:
        import numpy  # noqa: F401, PLC0415
        from PIL import Image  # noqa: F401, PLC0415
        from rapidocr_onnxruntime import RapidOCR  # noqa: F401, PLC0415
        return True
    except Exception:  # noqa: BLE001
        return False


def _get_engine() -> Any:
    global _ENGINE
    if _ENGINE is not None:
        return _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is not None:
            return _ENGINE
        try:
            from rapidocr_onnxruntime import RapidOCR  # noqa: PLC0415
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("本地 OCR 引擎（rapidocr_onnxruntime）未安装或不可用") from exc
        _ENGINE = RapidOCR()
        return _ENGINE


def _decode_image_data_url(image_data_url: str) -> bytes:
    raw_url = str(image_data_url or "").strip()
    m = _DATA_URL_RE.match(raw_url)
    if not m:
        raise ValueError("图片格式非法：仅支持 data:image/(png|jpg|webp|bmp|gif);base64,... 格式")
    b64 = re.sub(r"\s+", "", m.group(2))
    try:
        data = base64.b64decode(b64, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("图片 Base64 解码失败") from exc
    if not data:
        raise ValueError("图片内容为空")
    if len(data) > _MAX_IMAGE_BYTES:
        raise ValueError("图片超过 6MB 上限，请裁切或压缩后再试")
    return data


def extract_text_from_image_data_url(image_data_url: str) -> Tuple[str, Dict[str, Any]]:
    """对前端粘贴/上传的图片 data URL 执行本地离线 OCR，返回 `(text, meta)`。"""
    raw_bytes = _decode_image_data_url(image_data_url)
    try:
        import numpy as np  # noqa: PLC0415
        from PIL import Image  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("图像处理库（Pillow / NumPy）未安装") from exc

    try:
        img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
    except Exception as exc:  # noqa: BLE001
        raise ValueError("无法解析图片内容，请确认粘贴的是有效截图") from exc

    w, h = img.size
    scaled = False
    if min(w, h) < 240 and max(w, h) <= 1200:
        resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
        img = img.resize((min(w * 2, 2400), min(h * 2, 2400)), resampling)
        scaled = True

    engine = _get_engine()
    result, _elapse = engine(np.asarray(img))
    lines: List[str] = []
    if isinstance(result, list):
        for item in result:
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue
            txt = str(item[1] or "").strip()
            score = 1.0
            if len(item) >= 3:
                try:
                    score = float(item[2])
                except (TypeError, ValueError):
                    score = 1.0
            if txt and score >= _MIN_SCORE:
                lines.append(txt)

    text = "\n".join(lines)
    meta = {
        "engine": "rapidocr",
        "lines": len(lines),
        "width": w,
        "height": h,
        "upscaled": scaled,
    }
    return text, meta
