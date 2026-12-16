# -*- coding: utf-8 -*-
"""打分引擎 · 配置（权重 / 资金窗口 / 评级边界）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

FACTOR_KEYS: Sequence[str] = ("fund", "sector", "trend", "volprice", "value", "quality")
FACTOR_LABELS: Dict[str, str] = {"fund": "资金", "sector": "板块", "trend": "趋势", "volprice": "量价", "value": "估值", "quality": "质量"}
DEFAULT_CONFIG: Dict[str, Any] = {
    "version": 1,
    "weights": {"fund": 0.30, "sector": 0.20, "trend": 0.20, "volprice": 0.15, "value": 0.10, "quality": 0.05},
    "fund_windows": [[1, 0.15], [3, 0.20], [5, 0.25], [10, 0.25], [20, 0.15]],
    "grade_cutoffs": [],
    "grade_labels": ["S", "A", "B", "C", "D"],
    "grade_quantiles": [90, 70, 30, 10],
    "calibration": {},
}


def load_config(path: Optional[Path]) -> Dict[str, Any]:
    cfg: Dict[str, Any] = json.loads(json.dumps(DEFAULT_CONFIG))
    if path is not None and Path(path).is_file():
        cfg.update(json.loads(Path(path).read_text(encoding="utf-8")))
    return cfg


def save_config(cfg: Dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def fund_windows(cfg: Dict[str, Any]) -> List[int]:
    return [int(w) for w, _ in cfg.get("fund_windows") or DEFAULT_CONFIG["fund_windows"]]


def fund_window_weights(cfg: Dict[str, Any]) -> List[float]:
    return [float(x) for _, x in cfg.get("fund_windows") or DEFAULT_CONFIG["fund_windows"]]


def renormalize(weights: Dict[str, float], keep: Sequence[str]) -> Dict[str, float]:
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
    out.update(vals)
    return out


def cutoffs_usable(cfg: Dict[str, Any], mode_signature: str) -> tuple[bool, str]:
    if not (cfg.get("grade_cutoffs") or []):
        return False, "配置里没有评级边界（首跑用 --calibrate 反解）"
    stored = (cfg.get("calibration") or {}).get("mode_signature")
    if not stored:
        return True, "边界来自手写配置（未记口径签名），按可用处理"
    if stored != mode_signature:
        return False, "评级边界标定于另一套口径（%s ≠ %s），本次不用，需重跑 --calibrate" % (stored, mode_signature)
    return True, "边界口径一致"


def grade_of(score: Optional[float], cutoffs: Sequence[float], labels: Sequence[str]) -> Optional[str]:
    if score is None or not cutoffs:
        return None
    for cut, label in zip(cutoffs, labels):
        if score >= cut:
            return label
    return labels[len(cutoffs)] if len(labels) > len(cutoffs) else None
