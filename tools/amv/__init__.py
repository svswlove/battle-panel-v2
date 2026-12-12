# -*- coding: utf-8 -*-
"""开源版 AMV v9 活跃市值引擎包（纯 Python 标准库，零 numpy 硬依赖）。

模块组成：
  - `tools.amv.core`    : v9 死筹源有界递推核心算法（H=8.75, P=1.0, K=1.0122611396835115, INIT_RATIO=0.5）
  - `tools.amv.store`   : `amv_board.db` 建库 / 增量续算 + `sector_temp_latest.json` 导出
  - `tools.amv.exports` : AMV 三件套（`amv_regime_latest` / `amv_breadth_latest` / `position_cap_latest`）
                          + 全 A 880008（`all_a_latest`）导出
"""
from __future__ import annotations

from .core import (
    CALIBER_TAG,
    ENGINE_TAG,
    H,
    INIT_RATIO,
    K,
    P,
    is_bj,
    is_hs_a,
    run_v9_recursion,
    step_one_day_scalar,
)

__all__ = [
    "CALIBER_TAG",
    "ENGINE_TAG",
    "H",
    "INIT_RATIO",
    "K",
    "P",
    "is_bj",
    "is_hs_a",
    "run_v9_recursion",
    "step_one_day_scalar",
]
