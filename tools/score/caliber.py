# -*- coding: utf-8 -*-
"""打分引擎 · 口径台账。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from .config import FACTOR_KEYS, FACTOR_LABELS

MODE_PRIMARY = "primary"
MODE_SUBSTITUTE = "substitute"
MODE_MISSING = "missing"
_MODE_CN = {MODE_PRIMARY: "原生", MODE_SUBSTITUTE: "替代", MODE_MISSING: "缺"}


@dataclass
class FactorStatus:
    key: str
    mode: str
    use: str
    detail: str = ""
    reason: str = ""

    def short(self) -> str:
        return "%s=缺" % self.key if self.mode == MODE_MISSING else "%s=%s(%s)" % (self.key, self.use, _MODE_CN.get(self.mode, self.mode))

    def degraded_text(self) -> Optional[str]:
        if self.mode == MODE_PRIMARY:
            return None
        head = "%s（%s）" % (FACTOR_LABELS.get(self.key, self.key), self.key)
        if self.mode == MODE_MISSING:
            return "%s：缺 → 整因子不参与（%s）" % (head, self.reason or "无可用数据源")
        return "%s：%s → %s 替代" % (head, self.reason or "原生源不可用", self.use)


@dataclass
class Ledger:
    statuses: Dict[str, FactorStatus] = field(default_factory=dict)
    weights_effective: Dict[str, float] = field(default_factory=dict)
    renormalized: bool = False
    notes: List[str] = field(default_factory=list)

    def add(self, status: FactorStatus) -> FactorStatus:
        self.statuses[status.key] = status
        return status

    def get(self, key: str) -> FactorStatus:
        return self.statuses[key]

    def ordered(self) -> List[FactorStatus]:
        return [self.statuses[k] for k in FACTOR_KEYS if k in self.statuses]

    def available(self) -> List[str]:
        return [k for k in FACTOR_KEYS if k in self.statuses and self.statuses[k].mode != MODE_MISSING]

    def missing(self) -> List[str]:
        return [k for k in FACTOR_KEYS if k in self.statuses and self.statuses[k].mode == MODE_MISSING]

    def substituted(self) -> List[str]:
        return [k for k in FACTOR_KEYS if k in self.statuses and self.statuses[k].mode == MODE_SUBSTITUTE]

    def degraded(self) -> List[str]:
        return [t for k in FACTOR_KEYS if k in self.statuses and (t := self.statuses[k].degraded_text())]

    def line(self) -> str:
        weight_tag = "weights=重归一化" if self.renormalized else "weights=原权重"
        if not self.substituted() and not self.missing():
            return "六维全原生口径；" + weight_tag
        return "；".join([s.short() for s in self.ordered()] + [weight_tag])

    def signature(self) -> str:
        parts = ["%s:%s:%s" % (k, self.statuses[k].mode, self.statuses[k].use) for k in FACTOR_KEYS if k in self.statuses]
        w = ";".join("%s=%.4f" % (k, self.weights_effective.get(k, 0.0)) for k in FACTOR_KEYS)
        return "|".join(parts) + "|w:" + w

    def summary(self) -> str:
        n_p = sum(1 for k in FACTOR_KEYS if k in self.statuses and self.statuses[k].mode == MODE_PRIMARY)
        return "原生%d 替代%d 缺%d · %s" % (n_p, len(self.substituted()), len(self.missing()), "权重重归一化" if self.renormalized else "权重未改")


def make_status(key: str, mode: str, use: str, detail: str = "", reason: str = "") -> FactorStatus:
    return FactorStatus(key=key, mode=mode, use=use, detail=detail, reason=reason)


def missing_all(keys: Sequence[str], reason: str) -> List[FactorStatus]:
    return [make_status(k, MODE_MISSING, "无", reason=reason) for k in keys]
