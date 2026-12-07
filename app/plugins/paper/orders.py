# -*- coding: utf-8 -*-
"""app/core/paper/orders.py · 手工下单与条件单（paper-only，4.1.2 vendoring）

【来源】旧 engine/core/manual_orders.py 的 ManualOrderService 移植（2026-10-23 任务书 4.1.2），
改名 PaperOrderService。**整类删除实盘通道**（LiveManualBroker / _place_live /
_live_account_view / live_broker() / _live 参数 / 所有 trade_mode()=="live" 分支）：
纸面通道绝不允许存在真实下单路径（硬约束第 1 条）。

【职责】把「人点一下按钮」这件事做对：校验 → 走 PaperBroker 撮合 → 回报；条件单另存一份
计划文件，由 4.1.3 的 feed 撮合循环按最新价评估触发，触发后仍回到同一条下单主链。

【边界】
- **只服务纸面**：trade_mode() 永远返回 "paper"，live_order_enabled() 永远 False。
  这两个方法保留是为了让上层面板/前端旧代码不用改（它们还要读这个口径），
  但任何"切 live"的路径在本模块已不存在。
- 不新建撮合器：成交判定、账本记账、撤单全部复用 app/plugins/paper/broker.PaperBroker。
- 不直连行情：报价由调用方（feed / 插件）注入 quote dict，单测可注入固定值，零网络依赖。
- 写文件只走 app/plugins/paper/state.py（不直写或直接替换文件）。

【口径】
- 买入必须 100 股整数倍；卖出允许零股，但不得超过「可卖数量」。
- 可卖数量 = 纸面持仓 qty − 当日买入成交量（T+1 近似；纸面账本本身不记买入日期）。
- 限价单：能立即成交就成交（对手价优先），否则留 REPORTED 由 match_pending() 按后续价格补成交。
- 市价单：按注入的最新价成交（纸面口径，无滑点模型）。
- 单笔金额超过纸面总资产 10% 只给 warning，不阻断——手工单由人决定，闸门留给自动链。
- 非交易时段：市价单拒绝（没有对手盘）；限价单可挂但不成交（行情 fresh=False 时 _resolve_fill 返回 None）。

【落盘】（全部在 paths.PAPER_STATE_DIR 下，见 state.PaperPaths）
- 委托/成交：paper_trades.json（PaperBroker 既有）
- 账户：paper_account.json（PaperBroker 既有）
- 条件单：conditional_orders.json（本模块）
- 挂单冻结：manual_orders_state.json（本模块，按上交所 3.2.10）
- 手工优先锁：manual_lock.json（本模块）
- 急停：kill_switch.json（只读判定，active=True 时一律拒单；文件缺失 = 未急停）

【条件单状态机】
  ACTIVE ──触发且下单成功──► TRIGGERED
     ├────用户撤单──────────► CANCELLED
     ├────过期（valid_until）► EXPIRED
     └────触发但下单失败────► FAILED（附 reason，可在面板看见）
  OCO：同 group 的两条，任一触发后其余 ACTIVE 腿自动 CANCELLED（reason=oco_sibling）。

【本版改造点（相对旧 manual_orders.py）】
1. 删除 LiveManualBroker 整类、_place_live、_live_account_view、live_broker()、_live 参数；
2. trade_mode() 恒 "paper"、live_order_enabled() 恒 False（不再读 engine_state 的 live 开关）；
3. 所有 _read_json / _write_json_atomic 改为 state.read_json / state.atomic_write_json；
4. 路径缺省全部来自 state.get_paths(state_dir)，删掉对旧 common.paths.STATE_DIR 的依赖；
5. now_str / to_ts_code 就地实现（原 common.tsutil 依赖切断，口径逐字照抄：
   920xxx→北交所、6/5/9→沪、0/2/3→深、4/8→北交所，非法返回 None）。
"""
from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app.plugins.paper import broker as broker_mod
from app.plugins.paper import cond_orders as _cond_mod
from app.plugins.paper import state

COND_ACTIVE = _cond_mod.COND_ACTIVE
COND_TERMINAL = _cond_mod.COND_TERMINAL
COND_TYPES = _cond_mod.COND_TYPES
MIN_LOT = _cond_mod.MIN_LOT
SIGNAL_NAMES = _cond_mod.SIGNAL_NAMES
SINGLE_ORDER_CAP_RATIO = _cond_mod.SINGLE_ORDER_CAP_RATIO
PaperOrderError = _cond_mod.PaperOrderError
ManualOrderError = _cond_mod.ManualOrderError
now_str = _cond_mod.now_str
to_ts_code = _cond_mod.to_ts_code
_price_tick = _cond_mod._price_tick
_round_tick = _cond_mod._round_tick
_f = _cond_mod._f
_today8 = _cond_mod._today8
_CondOrdersMixin = _cond_mod._CondOrdersMixin

__all__ = [
    "COND_ACTIVE",
    "COND_TERMINAL",
    "COND_TYPES",
    "MIN_LOT",
    "ManualOrderError",
    "PaperOrderError",
    "PaperOrderService",
    "SIGNAL_NAMES",
    "SINGLE_ORDER_CAP_RATIO",
    "manual_locked",
    "mark_manual_lock",
    "now_str",
    "to_ts_code",
]

# 手工优先锁文件（模块级常量：保持旧调用方/测试可 monkeypatch；None = 用 state 的缺省路径）
MANUAL_LOCK_FILE: Optional[str] = None


def _manual_lock_path(path: Optional[Any] = None):
    """手工优先锁落地路径：显式 path → 模块级 MANUAL_LOCK_FILE（兼容 monkeypatch）→ state 缺省。"""
    if path:
        return path
    if MANUAL_LOCK_FILE:
        return MANUAL_LOCK_FILE
    return state.get_paths().manual_lock


def manual_locked(code: str, day: Optional[str] = None, path: Optional[Any] = None) -> bool:
    """当日该票是否已有手工单（互斥用：自动引擎看到 true 就不下单）。"""
    doc = state.read_json(_manual_lock_path(path), {}) or {}
    e = doc.get(str(code)) or {}
    return str(e.get("date") or "") == (day or _today8())


def mark_manual_lock(code: str, order_id: str = "", path: Optional[Any] = None) -> None:
    """落手工锁（2026-10-21 主人：手工优先，自动引擎让开）。"""
    p = _manual_lock_path(path)
    with state.locked(p):
        doc = state.read_json(p, {}) or {}
        doc[str(code)] = {"date": _today8(), "ts": now_str(), "order_id": str(order_id or "")}
        state.atomic_write_json(p, doc, audit_event="manual_lock.mark",
                                detail="%s %s" % (code, order_id))


def _default_session_ok() -> bool:
    """保守交易时段：工作日 09:30–11:30 / 13:00–15:00。"""
    now = datetime.now()
    if now.weekday() >= 5:
        return False
    hm = now.hour * 60 + now.minute
    return (570 <= hm < 690) or (780 <= hm < 900)


class PaperOrderService(_CondOrdersMixin):
    """手工委托 + 条件单（paper-only）。broker 可注入（单测用临时账本）。

    与旧 ManualOrderService 的差别（逐条见模块头「本版改造点」）：
    - 无实盘分支：trade_mode() 恒 "paper"，live_order_enabled() 恒 False；
    - 所有读写走 app/core/paper/state.py（paths.PaperPaths）；
    - 行情/信号/时段全部注入（session_ok / signal_provider / quotes），零外部依赖。
    """

    def __init__(self, broker=None, state_dir: Optional[Any] = None,
                 cond_path: Optional[Any] = None,
                 account_path: Optional[Any] = None, trades_path: Optional[Any] = None,
                 engine_state_path: Optional[Any] = None, session_ok=None,
                 kill_switch_path: Optional[Any] = None,
                 freeze_path: Optional[Any] = None):
        self._paths = state.get_paths(state_dir)
        self.state_dir = str(self._paths.root)
        if broker is None:
            broker = broker_mod.PaperBroker(state_dir=state_dir)
        self.broker = broker
        self.cond_path = str(cond_path or self._paths.conditions)
        self.account_path = str(account_path
                                or getattr(broker, "paper_account_path", None)
                                or self._paths.account)
        self.trades_path = str(trades_path
                               or getattr(broker, "paper_trades_path", None)
                               or self._paths.trades)
        self.engine_state_path = str(engine_state_path or self._paths.engine_state)
        self.kill_switch_path = str(kill_switch_path or self._paths.kill_switch)
        self.freeze_path = str(freeze_path or self._paths.freeze)
        self.manual_lock_path = str(self._paths.manual_lock)
        # 交易时段判定可注入（单测确定性）；缺省 = 工作日+连续竞价时段
        self._session_ok = session_ok or _default_session_ok
        # 信号买入判定由装配方注入（4.1.3 feed）；未注入 → 信号类条件单永不触发
        self.signal_provider = None
        self._place_lock = threading.Lock()

    # ------------------------------------------------------------------ 通用读取
    def trade_mode(self) -> str:
        """交易模式：恒为 "paper"（旧版读 engine_state 并可能返回 live —— 本版永久删除）。

        engine_state.json 仍**只读**保留（trade_mode 缺省 paper）；不存在也返回 paper，
        绝不回退 live（纸面模块不得因为文件缺失而切到真实通道）。
        """
        st = state.read_json(self.engine_state_path, {}) or {}
        mode = str(st.get("trade_mode") or "paper") if isinstance(st, dict) else "paper"
        return mode if mode == "paper" else "paper"

    def live_order_enabled(self) -> bool:
        """实盘下单开关：**恒 False**（纸面模块没有实盘下单路径，开关存在只为旧前端兼容）。"""
        return False

    def account(self) -> Dict[str, Any]:
        acct = state.read_json(self.account_path, None)
        if not isinstance(acct, dict) or "cash" not in acct:
            # 账本文件还未生成（首单前）：回落到 broker 的初始账本（含 initial_cash），
            # 不自己造一份，避免双源头。
            try:
                acct = self.broker.load_account()
            except Exception:  # noqa: BLE001
                acct = {}
        return acct or {}

    def cash(self) -> float:
        return float(self.account().get("cash") or 0.0)

    def position(self, code: str) -> Dict[str, Any]:
        return (self.account().get("positions") or {}).get(code) or {}

    def bought_today(self, code: str) -> int:
        """当日已买入成交量（T+1 近似：纸面账本不记可卖日，用当日成交反推）。"""
        day = _today8()
        total = 0
        for r in self._trades():
            if not isinstance(r, dict):
                continue
            if str(r.get("ts_code") or "") != code:
                continue
            if str(r.get("side") or "").upper() != "BUY":
                continue
            if str(r.get("status") or "") not in ("FILLED", "PARTIAL"):
                continue
            if str(r.get("created_at") or "")[:10].replace("-", "") != day:
                continue
            total += int(r.get("filled_qty") or 0)
        return total

    def available_qty(self, code: str) -> int:
        """可卖量 = 持仓 − 当日买入（T+1）− 挂单冻结。

        以当日成交推算为唯一口径（账本字段 available_qty 可能滞后或缺失；
        新买入当天无论字段如何都不可卖）。"""
        pos = self.position(code)
        qty = int((pos or {}).get("qty") or 0)
        return max(0, qty - self.bought_today(code) - self.frozen_qty(code))

    # ------------------------------------------------------------------ 挂单冻结（2026-10-21 按上交所 3.2.10）
    def _load_freeze(self) -> Dict[str, Any]:
        doc = state.read_json(self.freeze_path, {}) or {}
        frozen = doc.get("frozen") if isinstance(doc, dict) else None
        return frozen if isinstance(frozen, dict) else {}

    def _save_freeze(self, frozen: Dict[str, Any]) -> None:
        state.atomic_write_json(self.freeze_path,
                                {"version": 1, "frozen": frozen, "updated_at": now_str()},
                                audit_event="freeze.save",
                                detail="frozen=%d" % len(frozen))

    def frozen_cash(self) -> float:
        total = 0.0
        for e in self._load_freeze().values():
            if isinstance(e, dict) and e.get("kind") == "cash":
                total += float(e.get("price") or 0) * int(e.get("remaining_qty") or 0)
        return round(total, 2)

    def frozen_qty(self, code: str) -> int:
        total = 0
        for e in self._load_freeze().values():
            if isinstance(e, dict) and e.get("kind") == "qty" and e.get("code") == code:
                total += int(e.get("remaining_qty") or 0)
        return total

    def available_cash(self) -> float:
        return round(max(0.0, self.cash() - self.frozen_cash()), 2)

    def _sync_freeze(self, rec: Dict[str, Any]) -> None:
        """按委托当前状态重算冻结量（幂等）：未成交剩余继续冻，成交/撤单/废单释放。"""
        oid = str(rec.get("paper_order_id") or rec.get("order_id") or "")
        if not oid:
            return
        with state.locked(self.freeze_path):
            frozen = self._load_freeze()
            status = str(rec.get("status") or "")
            qty = int(rec.get("qty") or 0)
            filled = int(rec.get("filled_qty") or 0)
            remain = max(0, qty - filled)
            if status in ("REPORTED", "PARTIAL") and remain > 0:
                frozen[oid] = {"order_id": oid, "code": rec.get("ts_code"),
                               "kind": "cash" if str(rec.get("side")).upper() == "BUY" else "qty",
                               "price": float(rec.get("limit_price") or 0),
                               "qty": qty, "remaining_qty": remain}
            else:
                frozen.pop(oid, None)
            self._save_freeze(frozen)

    def _trades(self) -> List[Dict[str, Any]]:
        try:
            return self.broker.load_trades() or []
        except Exception:  # noqa: BLE001 - 账本读失败按空处理（校验侧另有现金/持仓兜底）
            return []

    def _maybe_expire_stale(self) -> None:
        """委托当日有效（上交所 3.3.18）：跨日后上一日的未成交单作废（隔夜单是次日新报的）。

        每个进程每天只扫一次（服务重启也安全：_expire_day 为 None 会重扫）。
        """
        today = _today8()
        if getattr(self, "_expire_day", None) == today:
            return
        self._expire_day = today
        for r in self._trades():
            if not isinstance(r, dict):
                continue
            if str(r.get("status")) not in ("REPORTED", "PARTIAL"):
                continue
            if str(r.get("source")) not in ("manual", "conditional"):
                continue
            d8 = str(r.get("created_at") or "")[:10].replace("-", "")
            if not d8 or d8 >= today:
                continue
            oid = r.get("paper_order_id")
            try:
                self.broker.cancel(oid)
                self._sync_freeze(self.broker.get_trade(oid) or r)
            except Exception:  # noqa: BLE001 - 单笔过期失败不影响其他
                continue

    def list_orders(self, day: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        """当日委托（新→旧）。day=YYYYMMDD，缺省今天。"""
        self._maybe_expire_stale()
        d8 = day or _today8()
        out = []
        for r in self._trades():
            if not isinstance(r, dict):
                continue
            created = str(r.get("created_at") or "")
            if created[:10].replace("-", "") != d8:
                continue
            out.append(r)
        out.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        return out[:max(1, int(limit))]

    # ------------------------------------------------------------------ 下单
    def place(self, code: str, side: str, qty: int, price: Optional[float] = None,
              order_type: str = "limit", quote: Optional[Dict[str, Any]] = None,
              source: str = "manual", name: str = "", note: str = "",
              meta: Optional[Dict[str, Any]] = None,
              allow_off_hours: bool = False) -> Dict[str, Any]:
        """下手工单。返回 {order, warnings, account}。业务拒绝抛 PaperOrderError。

        **只有纸面撮合一条路**（旧版 trade_mode=live 分支已删除）。
        非交易时段：纸面同样拒——夜里下的单不可能成交，以前那样"立即成交"是假的。
        allow_off_hours 仅供条件单手动演练（force）使用。
        """
        ts_code = to_ts_code(code)
        if not ts_code:
            raise PaperOrderError(f"非法证券代码：{code!r}", "invalid")
        # 急停（安全三锁之一）：引擎急停期间一律禁止下单（手工单也不例外）
        ks = state.read_json(self.kill_switch_path, {}) or {}
        if isinstance(ks, dict) and ks.get("active"):
            raise PaperOrderError(
                f"引擎急停中（{ks.get('reason') or '急停未解除'}），禁止下单", "killed", 409)
        side_u = str(side or "").upper()
        if side_u not in ("BUY", "SELL"):
            raise PaperOrderError(f"非法方向：{side!r}（buy/sell）", "invalid")
        try:
            qty_i = int(qty)
        except (TypeError, ValueError):
            raise PaperOrderError(f"非法数量：{qty!r}", "invalid")
        if qty_i <= 0:
            raise PaperOrderError("数量必须大于 0", "invalid")
        if side_u == "BUY" and qty_i % MIN_LOT != 0:
            raise PaperOrderError(f"买入数量必须是 {MIN_LOT} 股整数倍（当前 {qty_i}）", "invalid")
        otype = str(order_type or "limit").lower()
        if otype not in ("limit", "market"):
            raise PaperOrderError(f"非法委托方式：{order_type!r}", "invalid")
        # 市价单必须有活跃行情；限价单任何时候都能挂（非交易时段挂着等，成交了才算）
        if otype == "market" and not allow_off_hours and not self._session_ok():
            raise PaperOrderError(
                "非交易时段不能下市价单（没有对手盘），请用限价挂单", "closed", 409)

        q = quote or {}
        last = _f(q.get("last"))
        if not last or last <= 0:
            raise PaperOrderError("没有可用实时价（行情不可达），已拒绝", "no_quote", 503)

        limit_up = _f(q.get("limit_up"))
        limit_down = _f(q.get("limit_down"))
        px = _f(price)
        if otype == "limit":
            if not px or px <= 0:
                raise PaperOrderError("限价单必须填写价格", "invalid")
            px = _round_tick(px, ts_code)
            if limit_up and px > limit_up + 1e-9:
                raise PaperOrderError(f"价格 {px:.2f} 高于涨停价 {limit_up:.2f}", "invalid")
            if limit_down and px < limit_down - 1e-9:
                raise PaperOrderError(f"价格 {px:.2f} 低于跌停价 {limit_down:.2f}", "invalid")
        else:
            px = _round_tick(last, ts_code)
        if otype == "limit" and q.get("fresh") is not False:
            self._check_price_cage(side_u, px, q, code=ts_code)

        warnings: List[str] = []
        amount = round(qty_i * px, 2)
        with self._place_lock:
            if side_u == "BUY":
                need = round(amount + broker_mod.calc_fee(amount, "BUY"), 2)
                cash = self.available_cash()          # 已扣除其他挂单冻结（3.2.10）
                if need > cash + 1e-6:
                    raise PaperOrderError(
                        f"可用资金不足：需 ¥{need:,.2f}（含费用），可用 ¥{cash:,.2f}（含挂单冻结）", "no_cash")
            else:
                avail = self.available_qty(ts_code)
                if qty_i > avail:
                    raise PaperOrderError(
                        f"可卖数量不足：可卖 {avail} 股（持仓 {int(self.position(ts_code).get('qty') or 0)} 股，"
                        f"当日买入不可卖），本次 {qty_i} 股", "no_position")

            total_asset = self._total_asset()
            if total_asset > 0 and amount > total_asset * SINGLE_ORDER_CAP_RATIO + 1e-6:
                warnings.append(
                    f"单笔 ¥{amount:,.0f} 超过纸面总资产 {int(SINGLE_ORDER_CAP_RATIO * 100)}%"
                    f"（¥{total_asset * SINGLE_ORDER_CAP_RATIO:,.0f}），手工单已放行")

            fill_px = self._resolve_fill(side_u, px, q, market=(otype == "market"), allow_stale=allow_off_hours)
            bar = None
            if fill_px is not None:
                vol_hand = 0
                try:
                    levels = (q.get("asks") if side_u == "BUY" else q.get("bids")) or []
                    vol_hand = int((levels[0] or {}).get("vol") or 0) if levels else 0
                except (TypeError, ValueError, IndexError):
                    vol_hand = 0
                bar = {"ts": now_str(), "open": fill_px, "high": fill_px, "low": fill_px,
                       "close": fill_px, "volume": float(vol_hand)}
            info = dict(meta or {})
            info.setdefault("name", name)
            info.setdefault("note", note)
            rec = self.broker.order(
                ts_code, qty_i, px, side=side_u.lower(), order_type=otype, bar=bar,
                kind="BUY" if side_u == "BUY" else "SELL",
                source=source, **info)
            rec.setdefault("paper_order_id", rec.get("order_id"))
            if rec.get("status") == "REJECTED":
                reason = rec.get("reject_reason") or (rec.get("record") or {}).get("reject_reason") or "未知原因"
                raise PaperOrderError(f"委托被拒：{reason}", "rejected", 409)
            try:
                mark_manual_lock(ts_code, rec.get("paper_order_id") or "", path=self.manual_lock_path)
            except Exception:  # noqa: BLE001 - 锁写失败不阻断下单
                pass
            self._sync_freeze(rec.get("record") or rec)

            if str(rec.get("status") or "") == "FILLED":
                sim = rec.get("simulation") or {}
                if sim.get("partial"):
                    warnings.append(f"部分成交 {rec.get('filled_qty')} 股（当分钟流动性不足，纸面模拟）")
            else:
                warnings.append(f"已挂单：买一/卖一真正打到 {px:.2f} 才成交，期间可随时撤单")
            return {"order": rec, "warnings": warnings, "account": self._account_view()}

    def _check_price_cage(self, side_u: str, px: float, quote: Dict[str, Any],
                          code: str = "") -> None:
        """有效申报价格范围（上交所 3.3.14）：买≤基准×102% 与 基准+10 个跳动 孰高；卖对称。"""
        q = quote or {}
        asks = q.get("asks") or []
        bids = q.get("bids") or []
        last = _f(q.get("last"))
        tick = _price_tick(code) if code else 0.01
        if side_u == "BUY":
            base = _f((asks[0] or {}).get("price")) if asks else None
            base = base or (_f((bids[0] or {}).get("price")) if bids else None) or last
            if not base:
                return
            hi = max(base * 1.02, base + 10 * tick)
            if px > hi + 1e-9:
                raise PaperOrderError(
                    f"超价格笼子：买入价 {px:.2f} > {hi:.2f}（基准 {base:.2f}×102% 与 +0.10 孰高），"
                    f"实盘会废单", "price_cage")
        else:
            base = _f((bids[0] or {}).get("price")) if bids else None
            base = base or (_f((asks[0] or {}).get("price")) if asks else None) or last
            if not base:
                return
            lo = min(base * 0.98, base - 10 * tick)
            if px < lo - 1e-9:
                raise PaperOrderError(
                    f"超价格笼子：卖出价 {px:.2f} < {lo:.2f}（基准 {base:.2f}×98% 与 -0.10 孰低），"
                    f"实盘会废单", "price_cage")

    def _resolve_fill(self, side_u: str, limit_px: float, quote: Dict[str, Any],
                      market: bool = False, allow_stale: bool = False) -> Optional[float]:
        """纯函数：根据盘口判能否**立即**成交，返回成交价；不能 → None（挂单等）。

        买：卖一价 ≤ 限价 → 吃卖一（价优）；无卖一 → 回退 last。
        卖：买一价 ≥ 限价 → 砸买一；无买一 → 回退 last。
        行情不新鲜（非交易时段/停牌）→ 不成交（除非 allow_stale 演练）。
        市价：有新鲜 last → 按 last 成交。
        """
        q = quote or {}
        if not allow_stale and q.get("fresh") is False:
            return None
        last = _f(q.get("last"))
        if not last or last <= 0:
            return None
        # 封板检测：显式给出了盘口两档且买一空/卖一空时视为涨跌停封死，禁止成交
        if side_u == "BUY" and "asks" in q and (q.get("asks") or []) == [] and q.get("bids"):
            return None
        if side_u == "SELL" and "bids" in q and (q.get("bids") or []) == [] and q.get("asks"):
            return None
        if market:
            return last
        if side_u == "BUY":
            asks = q.get("asks") or []
            best = _f((asks[0] or {}).get("price")) if asks else None
            ref = best if (best and best > 0) else last
            return min(ref, limit_px) if ref <= limit_px + 1e-9 else None
        bids = q.get("bids") or []
        best = _f((bids[0] or {}).get("price")) if bids else None
        ref = best if (best and best > 0) else last
        return max(ref, limit_px) if ref >= limit_px - 1e-9 else None

    def cancel_order(self, order_id: str) -> Dict[str, Any]:
        """撤单（纸面）。已成交/已撤/已拒 → 409 业务拒绝（不静默成功）。"""
        oid = str(order_id or "").strip()
        if not oid:
            raise PaperOrderError("缺少委托号", "invalid")
        rec = self.broker.get_trade(oid)
        if rec is None:
            raise PaperOrderError(f"委托不存在：{oid}", "invalid", 404)
        if str(rec.get("status") or "") in ("FILLED", "CANCELLED", "REJECTED"):
            raise PaperOrderError(f"该委托已是终态（{rec.get('status')}），不能撤", "invalid", 409)
        ok = self.broker.cancel(oid)
        if not ok:
            raise PaperOrderError("撤单失败（可能刚成交），请刷新后重试", "invalid", 409)
        self._sync_freeze(self.broker.get_trade(oid) or {"paper_order_id": oid, "status": "CANCELLED"})
        return {"order_id": oid, "status": "CANCELLED"}

    def match_pending(self, quotes: Dict[str, Dict[str, Any]],
                      only_sources: Tuple[str, ...] = ("manual", "conditional")) -> List[Dict[str, Any]]:
        """挂单补成交：按最新价判断限价单是否轮到成交，成交走 reconcile_fill（与对账同路径）。

        2026-10-21 修（主人报 002099 夜里成交）：非交易时段一律不撮合——收盘后的"最新价"
        不是对手盘，拿它成交等于凭空成交。交易时段内仍看 quote.fresh。
        """
        if not self._session_ok():
            return []
        self._maybe_expire_stale()
        filled = []
        for r in self._trades():
            if not isinstance(r, dict):
                continue
            if str(r.get("status") or "") not in ("REPORTED", "PARTIAL"):
                continue
            src = str(r.get("source") or "")
            if only_sources and src not in only_sources:
                continue
            code = str(r.get("ts_code") or "")
            q = quotes.get(code) or {}
            last = _f(q.get("last"))
            lp = _f(r.get("limit_price")) or 0.0
            if not last or last <= 0 or lp <= 0:
                continue
            side = str(r.get("side") or "").upper()
            if str(r.get("order_type") or "") == "market":
                px = self._resolve_fill(side, lp, q, market=True)
            else:
                px = self._resolve_fill(side, lp, q)
            if px is None:
                continue
            try:
                res = self.broker.reconcile_fill(
                    r.get("paper_order_id"), filled_price=_round_tick(px, code),
                    matched_bar_ts=q.get("quote_time"), note="manual_match")
                if res.get("changed"):
                    self._sync_freeze(self.broker.get_trade(r.get("paper_order_id")) or r)
                    filled.append(res)
            except Exception:  # noqa: BLE001 - 单笔补成交失败不影响其他
                continue
        return filled

    # ------------------------------------------------------------------ 内部
    def _total_asset(self) -> float:
        cash = self.cash()
        mv = 0.0
        for _code, p in (self.account().get("positions") or {}).items():
            try:
                mv += float(p.get("qty") or 0) * float(p.get("cost_price") or 0)
            except (TypeError, ValueError):
                continue
        return round(cash + mv, 2)

    def _account_view(self) -> Dict[str, Any]:
        """账户摘要（纸面口径；旧版 live 分支已删除）。

        持仓附上可卖量（T+1 近似）——前端快捷比例按这个算，不在 UI 侧重算一套口径。"""
        acct = self.account()
        total = self._total_asset()
        pos = {}
        for code, p in (acct.get("positions") or {}).items():
            row = dict(p) if isinstance(p, dict) else {}
            row["available_qty"] = self.available_qty(code)
            pos[code] = row
        return {"available_cash": self.available_cash(), "total_asset": total,
                "frozen_cash": self.frozen_cash(),
                "positions": pos,
                "updated_at": acct.get("updated_at") or now_str()}

    def account_view(self) -> Dict[str, Any]:
        """对外账户摘要（HTTP 层用；与 _account_view 同一实现，仅公开入口）。"""
        return self._account_view()

    # ------------------------------------------------------------------ feed 订阅清单
    def wanted_codes(self) -> List[str]:
        """feed 订阅清单 = 持仓 + ACTIVE 条件单 + REPORTED/PARTIAL 挂单，去重排序（4.1.3 用）。"""
        codes = set()
        for code, p in (self.account().get("positions") or {}).items():
            try:
                if int((p or {}).get("qty") or 0) > 0:
                    codes.add(str(code))
            except (TypeError, ValueError):
                continue
        for c in self._load_cond().get("orders") or []:
            if isinstance(c, dict) and str(c.get("status")) == COND_ACTIVE and c.get("code"):
                codes.add(str(c.get("code")))
        for r in self._trades():
            if isinstance(r, dict) and str(r.get("status")) in ("REPORTED", "PARTIAL") and r.get("ts_code"):
                codes.add(str(r.get("ts_code")))
        return sorted(codes)
