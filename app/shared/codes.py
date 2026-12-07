# -*- coding: utf-8 -*-
"""A 股/板块代码归一与后缀推断纯函数。"""
from __future__ import annotations

from typing import Any, Optional


def digits6(raw: Any, n: int = 6) -> str:
    """取前 n 位纯数字（'881166.TI' → '881166'）；不足 → 原串 strip。"""
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return s[:n] if len(s) >= n else str(raw or "").strip()


def suffix_of(code6: str) -> Optional[str]:
    """6 位码 → 交易所后缀（920→BJ 先于 9→SH）；无法判定 → None。"""
    if len(code6) != 6 or not code6.isdigit():
        return None
    if code6.startswith("920"):
        return "BJ"
    if code6[:3] in ("880", "881", "884", "885"):
        return "SH"
    head = code6[0]
    if head in "48":
        return "BJ"
    if head in "569":
        return "SH"
    if head in "013":
        return "SZ"
    return None
