# -*- coding: utf-8 -*-
"""打分引擎 · 口径台账（每个因子用了什么 / 替代了什么 / 缺了什么）

职责
    把「这一跑到底用的是哪套口径」变成产物里的结构化字段，而不是散落在日志里。
    产出三样东西：
      · `meta.caliber` 末尾的口径串（`fund=turnover_share(替代);quality=缺;weights=重归一化`）
      · `meta.degraded` 列表（哪几维降级了、为什么）
      · `calibration signature`（口径指纹，供评级边界判断「这套边界还作不作数」）

设计初心
    1. **口径诚实是硬要求**：拿到仓库的人大概率没有 AMV 引擎、没有 track_pool，跑出来的分数
       跟生产版不是一回事。产物必须自己说清这件事，不能让人拿着降级分数当 AMV 口径用。
    2. 一个因子三种状态，词汇固定，别造同义词：`primary`（原生）/ `substitute`（替代）/
       `missing`（缺，整因子不参与）。前端、文档、回执都用这三个词。
    3. 台账只记录、不判断：某个替代口径好不好，是人在回执里说的话，不是代码里的结论。

上下游
    上游：sources.py 每个因子取数结束时登记一条 FactorStatus。
    下游：compose.py 写进 meta；score_engine.py 打印摘要；config.cutoffs_usable 比对签名。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from .config import FACTOR_KEYS, FACTOR_LABELS

#: 因子状态三值（固定词汇，别造同义词）
MODE_PRIMARY = "primary"
MODE_SUBSTITUTE = "substitute"
MODE_MISSING = "missing"

_MODE_CN = {MODE_PRIMARY: "原生", MODE_SUBSTITUTE: "替代", MODE_MISSING: "缺"}


@dataclass
class FactorStatus:
    """一个因子的取数结论。"""

    key: str                       # fund / sector / trend / volprice / value / quality
    mode: str                      # primary | substitute | missing
    use: str                       # 口径短名（fund=turnover_share 里的 turnover_share）
    detail: str = ""               # 一句话：用了哪个库/接口、到哪天
    reason: str = ""               # substitute / missing 的原因（原生留空）

    def short(self) -> str:
        """`fund=turnover_share(替代)` / `quality=缺` / `trend=track_pool_kline(原生)`。"""
        if self.mode == MODE_MISSING:
            return "%s=缺" % self.key
        return "%s=%s(%s)" % (self.key, self.use, _MODE_CN.get(self.mode, self.mode))

    def degraded_text(self) -> Optional[str]:
        """降级条目：`资金：amv_board 缺失 → eltdx 成交额份额替代`（原生 → None）。"""
        if self.mode == MODE_PRIMARY:
            return None
        head = "%s（%s）" % (FACTOR_LABELS.get(self.key, self.key), self.key)
        if self.mode == MODE_MISSING:
            return "%s：缺 → 整因子不参与（%s）" % (head, self.reason or "无可用数据源")
        return "%s：%s → %s 替代" % (head, self.reason or "原生源不可用", self.use)


@dataclass
class Ledger:
    """口径台账。因子必须按 FACTOR_KEYS 顺序登记，缺项由 finish() 补齐。"""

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
        """按 FACTOR_KEYS 固定顺序返回（字典插入顺序不可依赖：补登记会打乱顺序）。"""
        return [self.statuses[k] for k in FACTOR_KEYS if k in self.statuses]

    # ---------------------------------------------------------------- 派生视图
    def available(self) -> List[str]:
        """真正参与总分的因子（原生 + 替代）。"""
        return [k for k in FACTOR_KEYS
                if k in self.statuses and self.statuses[k].mode != MODE_MISSING]

    def missing(self) -> List[str]:
        return [k for k in FACTOR_KEYS
                if k in self.statuses and self.statuses[k].mode == MODE_MISSING]

    def substituted(self) -> List[str]:
        return [k for k in FACTOR_KEYS
                if k in self.statuses and self.statuses[k].mode == MODE_SUBSTITUTE]

    def degraded(self) -> List[str]:
        out = []
        for key in FACTOR_KEYS:
            st = self.statuses.get(key)
            if st is None:
                continue
            text = st.degraded_text()
            if text:
                out.append(text)
        return out

    def line(self) -> str:
        """口径串：全原生时只报「全原生」，一旦降级就把每个因子逐个点名。

        形状固定成 `fund=turnover_share(替代);quality=缺;weights=重归一化`——
        看产物的人扫一眼就知道这份分数不是 AMV 全口径。
        """
        parts = [s.short() for s in self.ordered()]
        weight_tag = "weights=重归一化" if self.renormalized else "weights=原权重"
        if not self.substituted() and not self.missing():
            return "六维全原生口径；" + weight_tag
        return "；".join(parts + [weight_tag])

    def signature(self) -> str:
        """口径指纹（评级边界用）：因子状态 + 生效权重，任何一项变都不认旧边界。"""
        parts = ["%s:%s:%s" % (k, self.statuses[k].mode, self.statuses[k].use)
                 for k in FACTOR_KEYS if k in self.statuses]
        w = ";".join("%s=%.4f" % (k, self.weights_effective.get(k, 0.0)) for k in FACTOR_KEYS)
        return "|".join(parts) + "|w:" + w

    def summary(self) -> str:
        """一行摘要（日志/回执用）：`原生4 替代1 缺1 · 权重重归一化`。"""
        n_p = sum(1 for k in FACTOR_KEYS if k in self.statuses
                  and self.statuses[k].mode == MODE_PRIMARY)
        n_s = len(self.substituted())
        n_m = len(self.missing())
        tail = "权重重归一化" if self.renormalized else "权重未改"
        return "原生%d 替代%d 缺%d · %s" % (n_p, n_s, n_m, tail)


def make_status(key: str, mode: str, use: str, detail: str = "", reason: str = "") -> FactorStatus:
    return FactorStatus(key=key, mode=mode, use=use, detail=detail, reason=reason)


def missing_all(keys: Sequence[str], reason: str) -> List[FactorStatus]:
    return [make_status(k, MODE_MISSING, "无", reason=reason) for k in keys]
