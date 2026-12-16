# -*- coding: utf-8 -*-
"""app/core/paper/broker.py · 纸面下单路由（paper-only，4.1.2 vendoring）

【来源】旧 engine/core/paper_broker.py 的 PaperBroker 逐字移植（2026-10-23 任务书 4.1.2）。
口径（撮合规则 / 费用 / 幂等 / 补账）一行不改，只做「切断旧依赖」的改造，见文末
「本版改造点」清单。

硬约束：**只服务纸面**。本模块不 import 任何真实行情/交易库，不存在任何真实下单调用路径
——任何 order 调用只产生纸面记录（账本落盘见 app/core/paper/state.py）。

撮合规则（用当分钟 OHLC 判断成交可行性）：
- 限价买：分钟 low ≤ 限价 → 成交；成交价 = open（若 open ≤ 限价，跳空低开按开盘价）否则 = 限价
- 限价卖：分钟 high ≥ 限价 → 成交；成交价 = open（若 open ≥ 限价）否则 = 限价
- 市价（§14.4 对手方最优）：按分钟 open 成交
- 部分成交模拟：partial_ratio_override 设定确定性比例（回放测试用）；
  否则按当分钟成交量折算流动性（量 < 订单股数 → 部分成交），量足够 → 全额成交
- 撤单：cancel(order_id, retry_market=True) 模拟市价重试（§3 撤单失败市价重试1次）

落盘（本版唯一落盘 = 纸面账本，走 state.atomic_write_json）：
- paper_trades.json —— 滚动交易记录（§6 凯利统计来源 / §8 对账输入）
- paper_account.json —— 独立账本（每笔成交原子更新）
（旧版还双写 data/panel/intraday.json signals 段；4.1.2 起**删除**，信号流水归 4.1.3 的
 core feed + paper 插件，纸面模块不再碰生产 panel JSON。）

T6 信号流水溯源（2026-08-27）：record 带 batch_seq（分批建仓第几批，来自
battle_plan.batch.slices[].seq，auto_buy._execute_trigger 下发）；name 缺失时
由注入的 name_resolver 回填（本版不读作战表，缺省返回空、落盘侧兜底 ts_code）。

Q1 共享层对接（2026-09-12）：本类与订单管理链组成订单管理——超时撤单/重挂/OCO 互锁策略
在共享层（纸面/实盘共用一套状态机），本类只承担 paper 通道（order/cancel/query_align/
get_trade 同形接口）；cancel 对 FILLED 单返回 False（已成交不可撤，防御层防撤单覆盖错账）。

P4 幂等终闸（2026-09-19）：record 新增 idem_key（通道/批次粒度判重键，由调用方按来源生成：
量比=VOL_RATIO:{ts_code}、择机=WATCH:{watch_id}:{seq}、预案=PLAN:{plan_id}:{seq}、
combo=COMBO:{ts_code}:{batch}、尾盘=EOD:{ts_code}；禁止价格判重，低吸/量比分批同票多笔合法）。
order() 在账本统一锁内查「同 idem_key 当日已成交（FILLED/PARTIAL）→ 新单 REJECTED
不入撮合不入账」——两实例同 tick 并发下单在锁内串行化，必有一方命中
（堵 2026-09-18 603009 量比双买形态，当日两笔均即时 FILLED 不在 P4③ 活跃单口径内的逃逸缺口）。
仅当日（跨日自动放行，量比 bought 跨日重置语义一致）；判重键不落日期，按 created_at 日期比对。

本版改造点（相对旧 engine/core/paper_broker.py，逐条对应任务书 §3.2）：
1. 路径全部来自 state.get_paths(state_dir)（PAPER_STATE_DIR），删掉对旧 common.paths 的
   PAPER_TRADES_DEFAULT / PAPER_ACCOUNT_DEFAULT / INTRADAY_DEFAULT 依赖；
2. 删除 write_intraday_signal / _write_intraday_signal_locked / _load_intraday / _day_summary
   （不再双写 data/panel/intraday.json），这些方法不导出；
3. 删除 close_prices_from_db（track_data 取价）→ close_price_provider 缺省 = 空字典价源；
4. 删除 name_from_battle_plan（读作战表 + common.names）→ name_resolver 注入，缺省返回空串；
5. _alert 改为 self.alert_sink(level, event, title, body)，缺省只写 audit，
   不再 import common.progress / push_queue；
6. 所有写文件走 state.atomic_write_json / state.locked（本模块不直写文件）；
7. 删除 1041 行之后的 _real_positions_map / _paper_positions_map / protect_scope_positions /
   protection_coverage / unprotected_holdings / protect_backfill_hook（自动引擎专用，本版不需要）。
"""
from __future__ import annotations

import os
import re
import time
from contextlib import contextmanager
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.plugins.paper import broker_acct as _acct_mod
from app.plugins.paper import state
from app.shared import ashare_matching

calc_fee = _acct_mod.calc_fee
is_non_equity_collateral = _acct_mod.is_non_equity_collateral
COMMISSION_RATE = _acct_mod.COMMISSION_RATE
MIN_COMMISSION = _acct_mod.MIN_COMMISSION
STAMP_RATE = _acct_mod.STAMP_RATE
TRANSFER_RATE = _acct_mod.TRANSFER_RATE
NON_EQUITY_COLLATERAL_CODES = _acct_mod.NON_EQUITY_COLLATERAL_CODES
NON_EQUITY_COLLATERAL_PREFIXES = _acct_mod.NON_EQUITY_COLLATERAL_PREFIXES
_BrokerAcctMixin = _acct_mod._BrokerAcctMixin

__all__ = [
    "ACTIVE_ORDER_STATUSES",
    "COMMISSION_RATE",
    "DEFAULT_ORDER_PREFIX",
    "INITIAL_CASH",
    "KIND_ORDER_PREFIX",
    "MIN_COMMISSION",
    "PaperBroker",
    "STAMP_RATE",
    "TRANSFER_RATE",
    "calc_fee",
    "is_non_equity_collateral",
]

# 纸面初始资金（元；2026-08-24 主人定 50 万）
INITIAL_CASH = state.INITIAL_CASH

# 交易费用（2026-10-21 主人定：佣金万 1、免 5）
#   佣金：成交额 × 0.01%（万 1；同日曾短暂改 1% 方便口算，已按主人口径回调）
#   印花税：卖出 × 0.05%（万 5，2023-08-28 后单边）
#   过户费：沪深双向 × 0.001%（万 0.1）
#   合计：买万 1.1，卖万 6.1
COMMISSION_RATE = 0.0001
MIN_COMMISSION = 0.0
STAMP_RATE = 0.0005
TRANSFER_RATE = 0.00001

# 账本锁等待预算（秒）：超时 fail-open + 告警留痕，绝不死等死锁
LEDGER_LOCK_TIMEOUT_S = 10.0

ACTIVE_ORDER_STATUSES = ("REPORTED", "PARTIAL")
KIND_ORDER_PREFIX = {"STOP": "PS", "TAKE_PROFIT": "PT"}
DEFAULT_ORDER_PREFIX = "PP"
_PROTECTED_SOURCES = ("manual_protect", "auto_backfill")
INTENTIONAL_NO_ANCHOR: Dict[str, str] = {
    "159583.SZ": "主人 2026-09-02 裁定：静默持有，不管；破 1.583 仅记录不催（存心无锚，非缺口）",
}


@contextmanager
def _noop_context():
    """锁不可用时的直通上下文（P2-3 fail-open 兜底，不阻断写入）。"""
    yield


class PaperBroker(_BrokerAcctMixin):
    """纸面券商。路径/时钟可注入（测试用临时文件与假时钟）。

    独立账本（第5件，2026-08-24 主人需求）：每笔成交（FILLED/PARTIAL）后原子更新
    paper_account.json —— {initial_cash, cash, positions, realized_pnl, equity_curve, stats}。
    持仓成本=移动加权；卖出按成本价结算 realized_pnl；equity_curve 按日记录 total
    （cash + Σ(qty>0 × 当日收盘价)，收盘价缺失的票按成本价并在条目 missing 标注 ——
    2026-10-22 主人定口径，见 _marked_equity）；stats.win_rate 从已平仓记录统计（前端胜率展示）。

    close_price_provider：估值价源注入口（codes, day → {code: price}）。缺省 = 空字典
    （全部按成本价降级并标 missing）；生产由 4.1.3 的 core 服务注入统一出口取价。
    测试注入确定性价源，零生产 IO。

    name_resolver：标的名称解析注入口（code → name）。缺省 = 空串（不编造；
    落盘侧兜底用 ts_code，前端只显示代码）。旧版直接读作战表 + 本地库，本版改为注入。

    alert_sink：撮合层告警出口（level, event, title, body）。缺省只写 audit.log；
    旧版走 common.progress + push_queue，本版全部断开（纸面模块不得反向依赖旧工程）。
    """

    def __init__(self, state_dir: Optional[Any] = None,
                 paper_trades_path: Optional[Any] = None,
                 paper_account_path: Optional[Any] = None,
                 initial_cash: float = INITIAL_CASH,
                 clock: Optional[Callable[[], float]] = None,
                 partial_ratio_override: Optional[float] = None,
                 seq_start: int = 1,
                 close_price_provider: Optional[Callable[[List[str], str], Dict[str, float]]] = None,
                 name_resolver: Optional[Callable[[str], str]] = None,
                 alert_sink: Optional[Callable[[str, str, str, str], None]] = None):
        # 路径口径：state_dir 决定账本目录（PAPER_STATE_DIR 或 PANEL_V2_PAPER_DIR），
        # 显式单文件路径覆盖对应那一项（更具体，单测直接指文件时用）。
        self._paths = state.get_paths(state_dir)
        self.state_dir = str(self._paths.root)
        if paper_trades_path:
            self.paper_trades_path = str(paper_trades_path)
            # 账本缺省跟随 trades 同目录（测试直接指 tmp 文件时账本自动隔离，零改调用方）
            self.paper_account_path = str(
                paper_account_path
                or os.path.join(os.path.dirname(self.paper_trades_path), state.ACCOUNT_NAME))
        else:
            self.paper_trades_path = str(self._paths.trades)
            self.paper_account_path = str(paper_account_path or self._paths.account)
        self.initial_cash = float(initial_cash)
        self.clock = clock or time.time
        self.partial_ratio_override = partial_ratio_override  # 0<r<1 强制部分成交比例（测试用）
        # 估值价源（缺省 = 空字典价源：全部按成本价降级，不读取任何外部库/文件）
        self.close_price_provider = close_price_provider or (lambda codes, day: {})
        # 名称解析（缺省 = 空串，不编造）
        self.name_resolver = name_resolver or (lambda code: "")
        # 告警出口（缺省 = 只落 audit.log）
        self.alert_sink = alert_sink
        self._seq = seq_start  # 兼容旧字段：PP 前缀起始序号（seq_start 语义不变）
        self._seqs: Dict[str, int] = {}          # P4①：分前缀计数器（惰性初始化，含磁盘地板）
        self._seq_seeded: Dict[str, bool] = {}   # P4①：前缀是否已扫盘定地板（旧号永不复用）

    # ---------------- 下单（同形接口 order(code, volume, price, side, order_type)） ----------------
    def order(self, code: str, volume: int, price: float, side: str = "buy",
              order_type: str = "limit", bar: Optional[Dict[str, Any]] = None,
              **meta) -> Dict[str, Any]:
        """纸面下单。返回 {"order_id", "status", "filled_qty", "filled_price", "simulation", "record"}。
        meta 可带：signal_id / name / kind / channel / source / trigger_time / trigger_type / condition /
                  decision_reason / t1_alert / note / is_stop（P4②：保护单标记）。绝不连柜台。
        P4③ 重复单检测：同 ts_code+同 side+同价活跃单已存在 → 新单 REJECTED（挂起）+ 告警 + 留痕。
        20260910-1048：单号分配 + 重复检测 + 入账三步收进同一把账本锁内原子完成——此前单号
        惰性扫盘定地板与重复检测都在锁外，多进程并发首单各自扫到同一地板 → 同号碰撞 →
        _upsert_trade 按 paper_order_id 互覆（两笔批次记账共用一笔实单，春风动力 seq2
        无单记账实证），且后单同价重复检测被竞态跳过。"""
        kind = str(meta.get("kind") or "BUY")
        side_u = side.upper()
        raw_bs = meta.get("batch_seq")
        record = {
            "paper_order_id": None,  # 锁内分配（见上）
            "signal_id": meta.get("signal_id"),
            "ts_code": code,
            "name": meta.get("name", ""),
            "side": side_u,
            "order_type": order_type,
            "limit_price": round(float(price), 3),
            "qty": int(volume),
            "filled_qty": 0,
            "filled_price": None,
            "status": "REPORTED",
            "kind": meta.get("kind", "BUY"),
            "channel": meta.get("channel", "A"),
            "source": meta.get("source", ""),
            "is_stop": bool(meta.get("is_stop")),  # P4②：保护单标记（止盈/止损/人工保护）
            "pre_hung": bool(meta.get("pre_hung")),  # L1 2026-09-03：真实预挂阶段标记（缺省 False=即时撮合）
            "batch_seq": (int(raw_bs) if raw_bs is not None else None),  # T6：分批建仓批次序号
            "idem_key": meta.get("idem_key"),  # P4 幂等终闸判重键（2026-09-19；通道/批次粒度，None=不判重）
            "trigger_time": meta.get("trigger_time"),
            "matched_bar": None,
            "simulation": None,
            "reject_reason": None,
            "pnl": None,
            "closed_at": None,
            "partial_ratio": meta.get("partial_ratio"),  # 单笔部分成交比例覆盖（测试/回放用）
            "created_at": self._now_str(),
        }
        with self._ledger_lock(self.paper_trades_path):
            trades = self.load_trades()
            order_id = self._next_order_id(kind, trades=trades)  # 惰性扫盘定地板（锁内，跨进程互斥）
            record["paper_order_id"] = order_id
            # T6：name 缺失 → name_resolver 回填（不编造，解析失败保持空、落盘侧兜底 ts_code）
            if not record["name"]:
                try:
                    record["name"] = str(self.name_resolver(code) or "")
                except Exception:  # noqa: BLE001 - 名称解析失败不阻断下单
                    record["name"] = ""
            # T+1 只在手工下单层强制（orders 读账本 available_qty）；此处只记 today_bought，
            # 不在撮合层硬拒——自动链/回放/单测的纸面卖出依赖既有语义，改这里会把 OCO/止损链全打崩。
            sim = self._simulate(record, bar)
            record["simulation"] = sim
            if sim["fill"]:
                record["status"] = "PARTIAL" if sim["partial"] else "FILLED"
                record["filled_qty"] = sim["fill_qty"]
                record["filled_price"] = round(sim["fill_price"], 3)
                record["matched_bar"] = (bar or {}).get("ts")
            else:
                record["status"] = "REPORTED"  # 挂单未成交（等状态机/后续分钟）
            # P4③ 重复单检测（锁内读）：同票同向同价活跃单已存在 → 后入挂起（REJECTED+留痕），不接撮合不入账
            dup = self._find_duplicate_active(record, trades=trades)
            if dup is not None:
                record["status"] = "REJECTED"
                record["reject_reason"] = f"duplicate_active_order: {dup.get('paper_order_id')}（同票同向同价活跃单已存在，后入挂起）"
                self._upsert_trade_locked(record, trades=trades)
                self._alert("warn", "ORDER_REJECTED", f"重复单挂起：{record['ts_code']}",
                            f"新单 {order_id} 与活跃单 {dup.get('paper_order_id')} 同票同向同价"
                            f"（{record['ts_code']} {side_u} @{record['limit_price']}），已挂起不入撮合")
                return {"order_id": order_id, "status": record["status"],
                        "filled_qty": 0, "filled_price": None,
                        "simulation": {"fill": False, "partial": False, "fill_qty": 0,
                                       "fill_price": None, "rule": "duplicate_active", "fake_fill": False},
                        "record": record, "rejected": True}
            # P4 幂等终闸（2026-09-19）：同票同通道（idem_key）当日已成交 → 后单 REJECTED，
            # 不入撮合不入账。在统一账本锁内原子判——两实例同 tick 并发下单在此串行化，
            # 后到者必命中先到者的 FILLED 记录（调用方前置预查为快检，本处为权威终闸）。
            if record.get("idem_key"):
                dup_fill = self._find_duplicate_filled_today(record, trades=trades)
                if dup_fill is not None:
                    record["status"] = "REJECTED"
                    record["reject_reason"] = (
                        f"duplicate_filled_today: {dup_fill.get('paper_order_id')}"
                        f"（同票同通道当日已成交，幂等终闸）")
                    self._upsert_trade_locked(record, trades=trades)
                    self._alert("warn", "ORDER_REJECTED", f"幂等终闸拒单：{record['ts_code']}",
                                f"新单 {order_id} 与当日成交 {dup_fill.get('paper_order_id')} 同票同通道"
                                f"（idem_key={record['idem_key']}），已拒绝不入撮合不入账（P4 幂等终闸）")
                    return {"order_id": order_id, "status": record["status"],
                            "filled_qty": 0, "filled_price": None,
                            "simulation": {"fill": False, "partial": False, "fill_qty": 0,
                                           "fill_price": None, "rule": "duplicate_filled_today",
                                           "fake_fill": False},
                            "record": record, "rejected": True}
            # 先判保护单覆盖，再记账并一次性落盘 paper_trades.json（省去 FILLED 单双写 fsync）
            if not self._check_protected_overwrite(record, trades):
                record["status"] = "REJECTED"
                record["reject_reason"] = "protected_order_overwrite_denied"
                return {"order_id": order_id, "status": record["status"],
                        "filled_qty": 0, "filled_price": None,
                        "simulation": {"fill": False, "partial": False, "fill_qty": 0,
                                       "fill_price": None, "rule": "protected_overwrite_denied", "fake_fill": False},
                        "record": record, "rejected": True}
            # 先把 record 放进内存 trades（让 _bookkeeping_locked -> _win_stats 立即看到本笔 pnl）
            replaced = False
            for i, t in enumerate(trades):
                if t.get("paper_order_id") == order_id:
                    trades[i] = record
                    replaced = True
                    break
            if not replaced:
                trades.append(record)
            self._bookkeeping_locked(record, bar, persist_trade=False, trades=trades)
            self._upsert_trade_locked(record, trades=trades, skip_protected_check=True)
        # 旧版此处调 write_intraday_signal 双写 data/panel/intraday.json；
        # 4.1.2 起**删除**（纸面模块不写生产 panel，信号流水归 4.1.3 的 core feed + paper 插件）。
        return {"order_id": order_id, "status": record["status"],
                "filled_qty": record["filled_qty"], "filled_price": record["filled_price"],
                "simulation": sim, "record": record}

    # ---------------- 撮合模拟（当分钟 OHLC） ----------------
    def _simulate(self, record: Dict[str, Any], bar: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if bar is None:
            return {"fill": False, "partial": False, "fill_qty": 0, "fill_price": None,
                    "rule": "no_bar", "fake_fill": False}
        qty = record["qty"]
        price = record["limit_price"]
        o, h, l = float(bar["open"]), float(bar["high"]), float(bar["low"])
        side, otype = record["side"], record["order_type"]

        if otype == "market":
            fillable = True
            fill_price = o
            rule = "market_open"
        elif side == "BUY":
            fillable = l <= price
            fill_price = o if o <= price else price
            rule = "buy_low_le_price"
        else:
            fillable = h >= price
            fill_price = o if o >= price else price
            rule = "sell_high_ge_price"

        if not fillable:
            return {"fill": False, "partial": False, "fill_qty": 0, "fill_price": None,
                    "rule": rule, "fake_fill": False,
                    "reason": f"当分钟{'low' if side == 'BUY' else 'high'}未触及限价"}
        # 部分成交模拟（优先级：单笔 partial_ratio > 构造参数 partial_ratio_override）
        ratio = record.get("partial_ratio")
        if ratio is None:
            ratio = self.partial_ratio_override
        if ratio is not None and 0 < ratio < 1:
            fill_qty = qty if qty < 100 else min(qty, max(100, int(qty * ratio)))
            partial = fill_qty < qty
        else:
            bar_shares, volume_explicit = ashare_matching.bar_volume_shares(
                bar, default_volume_unit="hands"
            )
            if volume_explicit and bar_shares <= 0:
                return {
                    "fill": False,
                    "partial": False,
                    "fill_qty": 0,
                    "fill_price": None,
                    "rule": "suspended_zero_volume",
                    "fake_fill": False,
                    "reason": "零成交量/停牌K线禁止成交",
                }
            if not volume_explicit:
                fill_qty, partial = qty, False  # 成交量字段完全缺省时的容错全额成交
            elif bar_shares >= qty:
                fill_qty, partial = qty, False
            else:
                fill_qty, partial = int(bar_shares), True
        return {"fill": True, "partial": partial, "fill_qty": int(fill_qty),
                "fill_price": round(fill_price, 3), "rule": rule, "fake_fill": False}

    # ---------------- 撤单（§3：失败→市价重试1次；retry_market 由状态机驱动） ----------------
    def cancel(self, order_id: str, order: Optional[Dict[str, Any]] = None,
               retry_market: bool = False, bar: Optional[Dict[str, Any]] = None) -> bool:
        """撤单模拟（持账本排他锁）。retry_market=True 时模拟市价单成交（对手方最优，§14.4）。
        返回 True=撤单成功；False=失败（触发状态机市价重试/告警路径）。"""
        with self._ledger_lock(self.paper_account_path):
            trades = self.load_trades()
            rec = None
            for t in trades:
                if t.get("paper_order_id") == order_id:
                    rec = t
                    break
            if rec is None:
                return False
            if rec.get("status") == "FILLED":
                return False
            if retry_market:
                if bar is not None:
                    rec["filled_qty"] = rec["qty"]
                    rec["filled_price"] = round(float(bar["open"]), 3)
                    rec["simulation"] = {"fill": True, "partial": False, "fill_qty": rec["qty"],
                                         "fill_price": rec["filled_price"], "rule": "market_retry",
                                         "fake_fill": False}
                rec["status"] = "CANCELLED"  # 市价重试后按已了结处理（纸面口径：撤单成功）
                rec["closed_at"] = self._now_str()
                self._bookkeeping_locked(rec, bar, persist_trade=False)
                self._upsert_trade_locked(rec, trades=trades)
                return True
            rec["status"] = "CANCELLED"
            rec["closed_at"] = self._now_str()
            self._upsert_trade_locked(rec, trades=trades)
            return True

    # ---------------- 超时对齐（§4：以柜台查询结果为准） ----------------
    def query_align(self, order_id: str) -> Dict[str, Any]:
        """纸面对齐：以本地纸面记录为"柜台口径"返回。"""
        rec = self.get_trade(order_id)
        if rec is None:
            return {"status": "REPORTED", "filled_qty": 0, "filled_price": None,
                    "reject_reason": "查无此单"}
        return {"status": rec["status"], "filled_qty": rec["filled_qty"],
                "filled_price": rec["filled_price"],
                "reject_reason": rec.get("reject_reason")}

    # ---------------- 记录读写 ----------------
    def _next_order_id(self, kind: str = "BUY", trades: Optional[List[Dict[str, Any]]] = None) -> str:
        """P4① 单号分命名空间 + 旧号永不复用：STOP→PS / TAKE_PROFIT→PT / 其余→PP。
        各前缀独立序号，首次使用时扫盘定地板（现存同前缀最大序号，重启/多实例不重号——
        事故根因：止盈/止损单 seq 重置后与旧单同号，被 _upsert_trade 按 paper_order_id 覆盖）。"""
        now = time.localtime(self.clock())
        stamp = time.strftime("%Y%m%d", now)
        prefix = KIND_ORDER_PREFIX.get(kind, DEFAULT_ORDER_PREFIX)
        disk_max = self._max_seq_on_disk(prefix, trades=trades)
        base = max(
            self._seqs.get(prefix, 0),
            disk_max,
            self._seq if prefix == DEFAULT_ORDER_PREFIX else 0,
        )
        self._seqs[prefix] = base + 1
        self._seq_seeded[prefix] = True
        if prefix == DEFAULT_ORDER_PREFIX:
            self._seq = self._seqs[prefix]
        return f"{prefix}{stamp}-{self._seqs[prefix]:04d}"

    def _max_seq_on_disk(self, prefix: str, trades: Optional[List[Dict[str, Any]]] = None) -> int:
        """现存 trades 中同前缀单号的最大序号（无 → 0）。保证旧号永不复用。"""
        plen = len(prefix)
        dash_pos = plen + 8
        best = 0
        for t in (self.load_trades() if trades is None else trades):
            oid = t.get("paper_order_id")
            if (isinstance(oid, str) and len(oid) > dash_pos + 1
                    and oid.startswith(prefix) and oid[dash_pos] == "-"
                    and oid[plen:dash_pos].isdigit()):
                tail = oid[dash_pos + 1:]
                if tail.isdigit():
                    v = int(tail)
                    if v > best:
                        best = v
        return best

    def _find_duplicate_active(
        self, record: Dict[str, Any], trades: Optional[List[Dict[str, Any]]] = None
    ) -> Optional[Dict[str, Any]]:
        """P4③：同 ts_code+同 side+同价（精确相等）活跃单（未终态）→ 返回旧单，无 → None。"""
        rec_oid = record.get("paper_order_id")
        rec_code = record.get("ts_code")
        rec_side = record.get("side")
        rec_px = float(record.get("limit_price"))
        for t in (self.load_trades() if trades is None else trades):
            if t.get("status") not in ACTIVE_ORDER_STATUSES:
                continue
            if t.get("paper_order_id") == rec_oid:
                continue
            if (t.get("ts_code") == rec_code
                    and t.get("side") == rec_side
                    and t.get("limit_price") is not None
                    and float(t.get("limit_price")) == rec_px):
                return t
        return None

    def _find_duplicate_filled_today(
        self, record: Dict[str, Any], trades: Optional[List[Dict[str, Any]]] = None
    ) -> Optional[Dict[str, Any]]:
        """P4 幂等终闸（2026-09-19）：同 idem_key 当日已成交（FILLED/PARTIAL）→ 返回旧单，无 → None。
        判重键=通道/批次粒度 idem_key（禁止价格判重——低吸/量比分批同票多笔合法，价格判重会误伤）；
        仅比对 created_at 为当日（跨日自动放行，与 vol_ratio bought 跨日重置语义一致）。
        调用点在 order() 统一账本锁内（锁内读，与 _find_duplicate_active 同纪律）。"""
        today = self._now_str()[:10]
        rec_oid = record.get("paper_order_id")
        rec_ik = record.get("idem_key")
        for t in (self.load_trades() if trades is None else trades):
            if t.get("idem_key") != rec_ik:
                continue
            if t.get("paper_order_id") == rec_oid:
                continue
            if t.get("status") not in ("FILLED", "PARTIAL"):
                continue
            if str(t.get("created_at") or "")[:10] != today:
                continue
            return t
        return None

    @staticmethod
    def _is_protected(trade: Dict[str, Any]) -> bool:
        """P4②：保护单判定（is_stop 标记 或 人工/补账保护来源）。"""
        return bool(trade.get("is_stop")) or str(trade.get("source") or "") in _PROTECTED_SOURCES

    def _alert(self, level: str, event: str, title: str, body: str) -> None:
        """撮合层告警（推送降级：缺省只落 audit.log，不抛不阻断）。

        旧版走 common.progress.append_progress + common.push_queue.push_event；本版
        alert_sink 由装配方注入（service.py 缺省只 audit），纸面模块不反向依赖旧工程。
        """
        try:
            state.audit("alert.%s.%s" % (str(level or "info"), str(event or "")),
                        "%s · %s" % (title, body),
                        root=os.path.dirname(self.paper_account_path) or None)
        except Exception:  # noqa: BLE001 - 留痕失败不影响主流程
            pass
        if self.alert_sink is not None:
            try:
                self.alert_sink(level, event, title, body)
            except Exception:  # noqa: BLE001 - 推送失败不阻断（同 progress 降级精神）
                pass

    def _now_str(self) -> str:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.clock()))

    def load_trades(self) -> List[Dict[str, Any]]:
        """读成交流水（宽容：文件缺失/损坏 → 空列表）。"""
        doc = state.read_json(self.paper_trades_path, None)
        if not isinstance(doc, dict):
            return []
        trades = doc.get("trades") or []
        return trades if isinstance(trades, list) else []

    def get_trade(self, order_id: str) -> Optional[Dict[str, Any]]:
        for t in self.load_trades():
            if t.get("paper_order_id") == order_id:
                return t
        return None

    @contextmanager
    def _ledger_lock(self, target_path: Optional[str] = None):
        """账本 RMW 跨进程排他锁上下文（P2-3，嗅嗅审查 2026-09-01）。
        多进程写方（下单/对账/日终重估/补账钩子）并发 read-modify-write
        同一账本 JSON，交错会丢更新错账。锁载体 = <账本锚点>.lock（vendored filelock）。
        ★ 统一锁锚点 = paper_account_path（不随被写文件变化）：upsert(paper_trades) 与
        bookkeeping/mtm(paper_account) 必须共用同一把锁，否则 trades/account 双锁跨文件
        竞态在 Windows 上仍会丢更新/PermissionError。锁超时 fail-open + 告警留痕。
        """
        anchor = str(self.paper_account_path or target_path or self.paper_trades_path)
        entered = False
        try:
            with state.locked(anchor, timeout_s=LEDGER_LOCK_TIMEOUT_S):
                entered = True
                yield
        except state.FileLockTimeout:
            if entered:      # 临界区内抛的 FileLockTimeout 不是本层的（原样上抛）
                raise
            # F2（嗅嗅审查 2026-09-02）：锁超时 fail-open 不得静默——补留痕（锚点+等待时长），
            # 与 atomic_write_json「绝不静默吞错账」精神对齐（_alert 走 audit 通道）。
            self._alert("warn", "LEDGER_LOCK_TIMEOUT",
                        f"账本锁超时 fail-open：anchor={os.path.basename(anchor)} "
                        f"wait={LEDGER_LOCK_TIMEOUT_S:.0f}s",
                        "降级直通，并发写方可能丢更新（下轮重试）")
            yield

    def _upsert_trade(self, record: Dict[str, Any]) -> bool:
        """按 paper_order_id upsert。P4②：目标为保护单时任何改写业务字段的覆盖 → 拒绝
        （拒绝 + 告警 + 原单留痕，返回 False）；同单状态推进（业务字段一致）放行。
        P2-3：整段 RMW 加跨进程锁，防多写方并发丢更新。"""
        with self._ledger_lock(self.paper_trades_path):
            return self._upsert_trade_locked(record)

    def _check_protected_overwrite(self, record: Dict[str, Any], trades: List[Dict[str, Any]]) -> bool:
        """P4②：保护单防覆盖检查；允许写入返回 True，拒绝返回 False 并告警。"""
        oid = record["paper_order_id"]
        for t in trades:
            if t.get("paper_order_id") == oid:
                if self._is_protected(t):
                    mutated = (t.get("side") != record.get("side")
                               or float(t.get("limit_price") or 0) != float(record.get("limit_price") or 0)
                               or int(t.get("qty") or 0) != int(record.get("qty") or 0)
                               or t.get("kind") != record.get("kind"))
                    if mutated:
                        self._alert("error", "ORDER_REJECTED",
                                    f"保护单覆盖拒绝：{t.get('paper_order_id')}（{t.get('ts_code')}）",
                                    f"保护单（kind={t.get('kind')} source={t.get('source') or '-'} "
                                    f"{t.get('side')} @{t.get('limit_price')} ×{t.get('qty')}）拒绝被改写为 "
                                    f"（kind={record.get('kind')} {record.get('side')} "
                                    f"@{record.get('limit_price')} ×{record.get('qty')}），原单保留")
                        return False
                break
        return True

    def _upsert_trade_locked(
        self,
        record: Dict[str, Any],
        trades: Optional[List[Dict[str, Any]]] = None,
        *,
        skip_protected_check: bool = False,
    ) -> bool:
        """（锁内实现，P2-3 拆出保持缩进可读）落盘走 state.atomic_write_json。"""
        if trades is None:
            trades = self.load_trades()
        if not skip_protected_check and not self._check_protected_overwrite(record, trades):
            return False
        oid = record["paper_order_id"]
        for i, t in enumerate(trades):
            if t.get("paper_order_id") == oid:
                trades[i] = record
                break
        else:
            trades.append(record)
        doc = {"schema_version": "1.0.0", "updated_at": self._now_str(), "trades": trades}
        state.atomic_write_json(self.paper_trades_path, doc,
                                audit_event="trades.upsert",
                                detail="%s %s %s" % (oid, record.get("status"),
                                                     record.get("ts_code")))
        return True
