# -*- coding: utf-8 -*-
"""打分引擎 · 配置（权重 / 资金窗口 / 评级边界）

职责
    一份 JSON 决定「六维怎么加权、资金看哪几个窗口、S/A/B/C/D 切在哪」，代码里不写死数值。
    `--calibrate` 由当日实跑分布反解评级边界后写回这里，下次直接读。

设计初心
    1. 权重与资金窗口是**口径**，必须可审、可改、可复现；夹在函数里就是不可见的魔法数。
       默认值仍与生产版逐字一致（fund .30 / sector .20 / trend .20 / volprice .15 /
       value .10 / quality .05，资金窗口 1/3/5/10/20 日；固定不调）。
    2. 评级边界**不预设**：不同数据口径（AMV 全口径 vs 只有日线的降级口径）分数分布完全不同，
       拿一套边界套两种口径就是编造评级。所以配置里记 `calibration.mode_signature`，
       口径一变，旧边界自动失效并留提示——宁可没有评级，不给假评级。
    3. 缺因子时权重重归一化到 1.0：这是「剩下几维按原比例放大」的唯一实现，别处不许再算一遍。

上下游
    上游：`--config` 指定的 JSON（默认落在产物目录 `<out>/score_config.json`，随产物走）。
    下游：compose.py（合成总分）、score_engine.py（--calibrate 写回）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

#: 六个因子的固定顺序（产物 dim_* 字段顺序、权重打印顺序都按它，别在别处另排）
FACTOR_KEYS: Sequence[str] = ("fund", "sector", "trend", "volprice", "value", "quality")

#: 因子的中文名（日志与 caliber 用）
FACTOR_LABELS: Dict[str, str] = {
    "fund": "资金", "sector": "板块", "trend": "趋势",
    "volprice": "量价", "value": "估值", "quality": "质量",
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "version": 1,
    "weights": {"fund": 0.30, "sector": 0.20, "trend": 0.20,
                "volprice": 0.15, "value": 0.10, "quality": 0.05},
    # 资金：1/3/5/10/20 日「占全市场比重」变化量，窗口与权重固定（不调，别当参数玩）
    "fund_windows": [[1, 0.15], [3, 0.20], [5, 0.25], [10, 0.25], [20, 0.15]],
    # 评级边界（总分，降序）：首跑 --calibrate 由实测分布反解后写入，不预设 75/62/45/32
    "grade_cutoffs": [],
    "grade_labels": ["S", "A", "B", "C", "D"],
    "grade_quantiles": [90, 70, 30, 10],
    # 标定台账：口径变了旧边界就不做数（见模块注释第 2 条）
    "calibration": {},
}


def load_config(path: Optional[Path]) -> Dict[str, Any]:
    """读配置；文件不存在 → 全用默认值（不报错，首跑就该是默认口径）。"""
    cfg: Dict[str, Any] = json.loads(json.dumps(DEFAULT_CONFIG))  # 深拷贝
    if path is not None and Path(path).is_file():
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        for key, value in raw.items():
            cfg[key] = value
    return cfg


def save_config(cfg: Dict[str, Any], path: Path) -> None:
    """原子写（先 .tmp 再 replace），避免半个 JSON 让下一次跑挂掉。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def fund_windows(cfg: Dict[str, Any]) -> List[int]:
    return [int(w) for w, _ in cfg.get("fund_windows") or DEFAULT_CONFIG["fund_windows"]]


def fund_window_weights(cfg: Dict[str, Any]) -> List[float]:
    return [float(x) for _, x in cfg.get("fund_windows") or DEFAULT_CONFIG["fund_windows"]]


def renormalize(weights: Dict[str, float], keep: Sequence[str]) -> Dict[str, float]:
    """把 keep 里的因子权重按原比例放大到合计 1.0；不保留的因子记 0.0。

    这是「整因子缺源」时的权重处理（与行内缺项重分是两件事，别混）：
    行内缺项 = 某只票某维没数；整因子缺源 = 这一维今天根本算不了。

    结果保留 6 位小数并把舍入残差补回最大那一项，保证 JSON 里逐项相加恰好等于 1.0
    （否则 0.39999999999999997 这种尾巴会让人以为权重算错了）。
    """
    kept = {k: float(weights.get(k, 0.0)) for k in keep if float(weights.get(k, 0.0)) > 0}
    total = sum(kept.values())
    out = {k: 0.0 for k in FACTOR_KEYS}
    if total <= 0:
        return out
    vals = {k: round(v / total, 6) for k, v in kept.items()}
    diff = round(1.0 - sum(vals.values()), 6)
    if diff:
        top = max(vals, key=lambda k: vals[k])
        vals[top] = round(vals[top] + diff, 6)
    for k, v in vals.items():
        out[k] = v
    return out


def cutoffs_usable(cfg: Dict[str, Any], mode_signature: str) -> tuple[bool, str]:
    """当前配置里的评级边界能不能用：口径签名对不上就不用（也不猜）。

    返回 (可用?, 说明)。没有 calibration 段（手写的旧配置）视为「未标定口径」，按可用处理，
    这是为了兼容生产版 `stock_score_config.json` 的字段形状。
    """
    cutoffs = cfg.get("grade_cutoffs") or []
    if not cutoffs:
        return False, "配置里没有评级边界（首跑用 --calibrate 反解）"
    cal = cfg.get("calibration") or {}
    stored = cal.get("mode_signature")
    if not stored:
        return True, "边界来自手写配置（未记口径签名），按可用处理"
    if stored != mode_signature:
        return False, "评级边界标定于另一套口径（%s ≠ %s），本次不用，需重跑 --calibrate" % (
            stored, mode_signature)
    return True, "边界口径一致"


def grade_of(score: Optional[float], cutoffs: Sequence[float],
             labels: Sequence[str]) -> Optional[str]:
    """按边界给评级；边界为空或分数缺失 → None（不拿默认档兜底）。"""
    if score is None or not cutoffs:
        return None
    for cut, label in zip(cutoffs, labels):
        if score >= cut:
            return label
    return labels[len(cutoffs)] if len(labels) > len(cutoffs) else None
