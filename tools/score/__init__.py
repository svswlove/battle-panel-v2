# -*- coding: utf-8 -*-
"""score —— 开源版个股六维打分引擎的实现包（CLI 在 `tools/score_engine.py`）。

模块分工
    config.py    权重 / 资金窗口 / 评级边界（唯一口径源）+ 整因子缺源时的权重重归一化
    stats.py     横截面百分位、加权平均（缺项重分）、分位数、名次（纯标准库）
    caliber.py   口径台账：每个因子 primary / substitute / missing，产出 meta.caliber
    tdx.py       eltdx（通达信协议）取数适配层——唯一 import eltdx 的地方，可选依赖
    sources.py   六个因子的取数入口，每个因子「原生 → 替代 → 缺」三档
    compose.py   子项 → 维度 → 总分 → 名次 → 评级 → 产物（格式契约的唯一出口）
    compare.py   两份产物对表（总分最大差 / 评级一致率 / 各维差）
    demo.py      自洽演示数据（离线可跑，拒绝写工作区）

读代码的顺序建议：compose.py 的 build_payload 看产物怎么来，sources.py 看数据怎么取，
caliber.py 看「这份产物到底是不是原生口径」。口径说明见 `docs/SCORE.md`。
"""

from __future__ import annotations

__all__ = ["caliber", "compare", "compose", "config", "demo", "sources", "stats", "tdx"]
__version__ = "1.0.0"
