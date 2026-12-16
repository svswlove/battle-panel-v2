# -*- coding: utf-8 -*-
"""本地离线 OCR（RapidOCR ONNX，懒加载线程安全单例）。"""
from __future__ import annotations

import base64
import io
import re
import threading
from typing import Any

_DATA_URL_RE = re.compile(r"^data:image/(png|jpe?g|webp|bmp|gif);base64,([A-Za-z0-9+/=\s]+)$", re.IGNORECASE)
_MAX_IMAGE_BYTES = 6 * 1024 * 1024
_MIN_SCORE = 0.45
_ENGINE_LOCK = threading.Lock()
_ENGINE: Any = None


def is_available() -> bool:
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
        if _ENGINE is None:
            try:
                from rapidocr_onnxruntime import RapidOCR  # noqa: PLC0415
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError("本地 OCR 引擎（rapidocr_onnxruntime）未安装或不可用") from exc
            _ENGINE = RapidOCR()
        return _ENGINE


def _decode_image_data_url(image_data_url: str) -> bytes:
    m = _DATA_URL_RE.match(str(image_data_url or "").strip())
    if not m:
        raise ValueError("图片格式非法：仅支持 data:image/(png|jpg|webp|bmp|gif);base64,... 格式")
    try:
        data = base64.b64decode(re.sub(r"\s+", "", m.group(2)), validate=True)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("图片 Base64 解码失败") from exc
    if not data:
        raise ValueError("图片内容为空")
    if len(data) > _MAX_IMAGE_BYTES:
        raise ValueError("图片超过 6MB 上限，请裁切或压缩后再试")
    return data


def extract_text_from_image_data_url(image_data_url: str) -> tuple[str, dict[str, Any]]:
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
    scaled = min(w, h) < 240 and max(w, h) <= 1200
    if scaled:
        resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
        img = img.resize((min(w * 2, 2400), min(h * 2, 2400)), resampling)

    result, _ = _get_engine()(np.asarray(img))
    lines: list[str] = []
    for item in result if isinstance(result, list) else ():
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        txt = str(item[1] or "").strip()
        try:
            score = float(item[2]) if len(item) >= 3 else 1.0
        except (TypeError, ValueError):
            score = 1.0
        if txt and score >= _MIN_SCORE:
            lines.append(txt)
    return "\n".join(lines), {"engine": "rapidocr", "lines": len(lines), "width": w, "height": h, "upscaled": scaled}
