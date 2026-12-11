# -*- coding: utf-8 -*-
"""mainline —— 开源/脱敏版 0AMV 主线雷达 v3 工具包（CLI 见 `tools/mainline_engine.py`）。

说明
    · 私有生产真引擎位于工作区外部且不进公开仓；本包仅提供：
      1) `--demo`：零外部依赖一键生成与 `app/plugins/sector` 100% 契约对齐的 v3 演示 JSON；
      2) `--data-dir`：仅用公开/基础 AMV 与 OHLCV 指标的开源通用降级基线（无私有策略参数）。
    · 全部代码仅依赖 Python 标准库，含严格写盘护栏，默认禁止覆写生产 `data/panel/`。
"""
from __future__ import annotations

__all__ = ["contract", "degraded", "demo"]
