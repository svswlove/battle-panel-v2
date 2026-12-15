# -*- coding: utf-8 -*-
"""app/plugins/sim/paper_bridge.py · 零破坏接管 paper.service 钩子适配器与旧流水只读导入。

双态路由规则：
  - 回放态 (`is_replay()`) → 永远自动接管并路由至当前活跃战役宇宙 `tm_campaign`；
  - 实盘态 (`not is_replay()`) → 默认不接管（`PANEL_V2_SIM_TAKEOVER_PAPER` 默认 `"0"`），直接回退原
    `paper.service` 钩子（零干扰既有 `paper` 插件与 `cond_watch_v2`）；仅当显式设置
    `PANEL_V2_SIM_TAKEOVER_PAPER="1"` 且未设测试目录覆盖 `PANEL_V2_PAPER_DIR` 时，接管实盘
    `ctx.paper` 路由至 `sim` 的 `live_paper` 宇宙。

合规边界：绝不 import `app.plugins.paper`（严守 R3 架构边界）；绝不写旧 `data/panel_v2/paper/`。
"""
from __future__ import annotations

import copy
import datetime as _dt
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable

from fastapi import HTTPException

from app.core import paths as _paths
from app.core.contract import (
    atomic_write_json_file,
    get_hook,
    get_sim_context,
    is_replay,
    register_hook as _register_contract_hook,
)
from app.plugins.sim import matching as _matching
from app.plugins.sim import replay as _replay
from app.plugins.sim.market_data import SimMarketData, date8_to_iso, norm_date8
from app.plugins.sim.matching import (
    apply_fill_to_state,
    build_spot_bar_from_pack,
    calc_fees,
    can_cancel_order,
    compute_available_qty,
    compute_equity,
    ensure_live_date_rolled,
    evaluate_cond_orders,
    execute_order,
    is_etf,
    is_trading_session,
    live_can_cancel_status,
    live_session_status,
    match_order,
    normalize_ts_code,
    round_price,
    sync_frozen_fields,
    sync_position_fields,
    universe_lock,
)
from app.plugins.sim.store import DEFAULT_INITIAL_CASH, SimStore, now_str, today8

__all__ = [
    "DEFAULT_LIVE_UID",
    "SimPaperOrderError",
    "SimPaperServiceAdapter",
    "collect_live_wanted_codes",
    "dispatch_live_quotes",
    "ensure_live_date_rolled",
    "ensure_live_universe",
    "has_duplicate_active_order",
    "import_legacy_paper",
    "is_live_paper_takeover_enabled",
    "load_legacy_paper_executions",
    "register_paper_bridge",
    "sync_paper_account_mirror",
]

DEFAULT_LIVE_UID = "live_default"

_DRIVE_LOCK = threading.Lock()
_LAST_DRIVE_TS: dict[str, float] = {}

_COND_LABELS: dict[str, tuple[str, str]] = {
    "stop_loss": ("SELL", "止损卖出"),
    "take_profit": ("SELL", "止盈卖出"),
    "trailing_sell": ("SELL", "回落卖出"),
    "rebound_buy": ("BUY", "反弹买入"),
    "breakout_buy": ("BUY", "突破买入"),
    "time_order": ("", "定时委托"),
    "breakeven_stop": ("SELL", "保本止损"),
    "ma5_break": ("SELL", "破五日线卖出"),
    "signal_buy": ("BUY", "信号买入"),
    "ma_pullback_buy": ("BUY", "回踩均线买入"),
    "key_k_break": ("BUY", "关键K低吸"),
}


def _ensure_feed_codes(ctx: Any, codes: Iterable[str]) -> None:
    """Best-effort 通知 ctx.feed.ensure 订阅指定标的，绝不抛异常阻断下单/建条件单。"""
    feed = getattr(ctx, "feed", None) if ctx is not None else None
    ensure_fn = getattr(feed, "ensure", None) if feed is not None else None
    if not callable(ensure_fn):
        return
    clean = sorted({normalize_ts_code(str(c)) for c in (codes or ()) if str(c or "").strip()})
    if not clean:
        return
    try:
        ensure_fn(clean)
    except Exception:  # noqa: BLE001
        pass


def has_duplicate_active_order(
    state: dict[str, Any],
    ts_code: str,
    side: str,
    order_type: str,
    price: float | None,
) -> bool:
    """检查 pending_orders 中是否已有同 (ts_code, side, order_type, round_price(price)) 的 REPORTED/PARTIAL 挂单。"""
    norm_c = normalize_ts_code(ts_code)
    side_u = str(side or "").upper()
    otype_l = str(order_type or "limit").lower()
    if otype_l != "limit" or price is None:
        return False
    try:
        px_f = float(price)
    except (TypeError, ValueError):
        return False
    if px_f <= 0:
        return False
    target_px = round_price(px_f, norm_c)
    for po in (state.get("pending_orders") or []):
        if not isinstance(po, dict):
            continue
        st_u = str(po.get("status") or "REPORTED").upper()
        if st_u not in ("REPORTED", "PARTIAL"):
            continue
        if (
            normalize_ts_code(str(po.get("ts_code") or "")) == norm_c
            and str(po.get("side") or "").upper() == side_u
            and str(po.get("order_type") or "limit").lower() == otype_l
        ):
            po_px = float(po.get("price") or po.get("limit_price") or 0.0)
            if po_px > 0 and abs(round_price(po_px, norm_c) - target_px) <= 1e-9:
                return True
    return False


def collect_live_wanted_codes(store: SimStore) -> list[str]:
    """汇总所有未归档 live_paper 宇宙的持仓/挂单/活跃条件单代码（去重排序）。"""
    codes: set[str] = set()
    try:
        universes = store.list_universes(mode="live_paper", include_archived=False)
    except Exception:  # noqa: BLE001
        return []
    for item in universes:
        if not isinstance(item, dict):
            continue
        uid = str(item.get("uid") or "").strip()
        if not uid:
            continue
        st = store.get_universe(uid)
        if not isinstance(st, dict) or st.get("archived"):
            continue
        for c, pos in (st.get("positions") or {}).items():
            if isinstance(pos, dict) and int(pos.get("qty") or 0) > 0:
                nc = normalize_ts_code(str(c))
                if nc:
                    codes.add(nc)
        for po in (st.get("pending_orders") or []):
            if isinstance(po, dict) and po.get("ts_code"):
                nc = normalize_ts_code(str(po["ts_code"]))
                if nc:
                    codes.add(nc)
        for co in (st.get("cond_orders") or []):
            if (
                isinstance(co, dict)
                and str(co.get("status") or "ACTIVE").upper() == "ACTIVE"
                and (co.get("ts_code") or co.get("code"))
            ):
                nc = normalize_ts_code(str(co.get("ts_code") or co.get("code") or ""))
                if nc:
                    codes.add(nc)
    return sorted(codes)


def dispatch_live_quotes(
    ctx: Any,
    store: SimStore,
    md: SimMarketData,
    batch: dict[str, dict[str, Any]],
) -> None:
    """将实时行情 batch 派发至所有存在挂单或活跃条件单的未归档 live_paper 宇宙（异常全吞绝不抛回 feed 线程）。"""
    if not isinstance(batch, dict) or not batch:
        return
    try:
        takeover = is_live_paper_takeover_enabled()
        universes = store.list_universes(mode="live_paper", include_archived=False)
        for item in universes:
            if not isinstance(item, dict):
                continue
            uid = str(item.get("uid") or "").strip()
            if not uid:
                continue
            if takeover and uid == DEFAULT_LIVE_UID:
                continue
            try:
                st = store.get_universe(uid)
                if not isinstance(st, dict) or st.get("archived"):
                    continue
                has_pend = bool(st.get("pending_orders"))
                has_cond = any(
                    isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE"
                    for co in (st.get("cond_orders") or [])
                )
                if not (has_pend or has_cond):
                    continue
                adp = SimPaperServiceAdapter(store, md, ctx, uid=uid, is_replay_mode=False)
                adp.on_quotes(batch)
            except Exception:  # noqa: BLE001 - 单宇宙异常绝不影响其他宇宙与 feed 线程
                continue
    except Exception:  # noqa: BLE001
        pass


class SimPaperOrderError(HTTPException):
    """兼容 paper/backend.py 的业务异常（FastAPI 路由层直接按 status_code 返回 JSON 错误）。"""

    def __init__(self, message: str, code: str = "invalid", status: int = 422) -> None:
        self.code = code
        self.status = status
        detail = f"{message}（{code}）" if code else message
        super().__init__(status_code=status, detail=detail)


def _state_to_paper_account_dict(state: dict[str, Any], trade_date: str | None = None) -> dict[str, Any]:
    """将 sim 宇宙 state 转为 paper/views.py 识别的 account 字典（含 cost_price 与 today_bought）。"""
    d8 = norm_date8(trade_date or state.get("trade_date")) or today8()
    positions_out: dict[str, dict[str, Any]] = {}
    for code, pos in (state.get("positions") or {}).items():
        if not isinstance(pos, dict):
            continue
        qty = int(pos.get("qty") or 0)
        if qty <= 0:
            continue
        frozen = max(0, int(pos.get("frozen_qty") or 0))
        avail_no_freeze = compute_available_qty({**pos, "frozen_qty": 0}, d8, code, state=state)
        avail = max(0, avail_no_freeze - frozen)
        today_bought = 0 if is_etf(code) else max(0, qty - avail_no_freeze)
        lots = pos.get("lots") or []
        opened = str(lots[0].get("buy_date") or d8) if lots and isinstance(lots[0], dict) else d8
        avg_cost = round(float(pos.get("avg_cost") or 0.0), 4)
        positions_out[code] = {
            "ts_code": code,
            "name": str(pos.get("name") or ""),
            "qty": qty,
            "available_qty": avail,
            "frozen_qty": frozen,
            "today_bought": today_bought,
            "cost_price": avg_cost,
            "avg_cost": avg_cost,
            "last_price": round(float(pos.get("last_price") or avg_cost), 4),
            "opened_at": date8_to_iso(opened) or opened,
        }
    return {
        "initial_cash": round(float(state.get("initial_cash") or DEFAULT_INITIAL_CASH), 2),
        "cash": round(float(state.get("cash") or 0.0), 2),
        "realized_pnl": round(float(state.get("realized_pnl") or 0.0), 2),
        "positions": positions_out,
        "updated_at": str(state.get("updated_at") or now_str()),
        "trade_date": date8_to_iso(d8) or d8,
        "source": f"sim:{state.get('uid')}",
    }


def sync_paper_account_mirror(store: SimStore, state: dict[str, Any]) -> Path:
    """在 sim 自身宇宙目录同步 paper_account.json 镜像（满足 paper/backend.py::paper_account 存在性检查）。"""
    uid = str(state["uid"])
    mirror_path = store.universe_dir(uid) / "paper_account.json"
    doc = _state_to_paper_account_dict(state)
    atomic_write_json_file(mirror_path, doc, indent=2)
    return mirror_path


def ensure_live_universe(store: SimStore) -> dict[str, Any]:
    """确保存在至少一个活跃实时模拟盘宇宙（默认 uid=live_default）。"""
    active = store.get_active_universe("live")
    if active is not None:
        if not (store.universe_dir(active["uid"]) / "paper_account.json").is_file():
            sync_paper_account_mirror(store, active)
        return active
    existing = store.get_universe(DEFAULT_LIVE_UID)
    if existing is not None and not existing.get("archived"):
        store.set_active_universe("live", DEFAULT_LIVE_UID)
        sync_paper_account_mirror(store, existing)
        return existing
    created = store.create_universe(
        name="主模拟盘",
        mode="live_paper",
        uid=DEFAULT_LIVE_UID,
        initial_cash=DEFAULT_INITIAL_CASH,
        trade_date=today8(),
        sim_time=now_str()[11:19],
        set_active=True,
    )
    sync_paper_account_mirror(store, created)
    return created


def _exec_to_paper_trade(ex: dict[str, Any]) -> dict[str, Any]:
    d8 = norm_date8(ex.get("trade_date")) or today8()
    iso = date8_to_iso(d8)
    ts_raw = str(ex.get("ts") or "")
    hms = ts_raw[11:19] if len(ts_raw) >= 19 else "10:00:00"
    created = f"{iso} {hms}" if iso else (ts_raw or now_str())
    oid = str(ex.get("order_id") or ex.get("exec_id") or "")
    px = round(float(ex.get("price") or 0.0), 4)
    qty = int(ex.get("qty") or 0)
    return {
        "paper_order_id": oid,
        "order_id": oid,
        "ts_code": str(ex.get("ts_code") or ""),
        "code": str(ex.get("ts_code") or ""),
        "name": str(ex.get("name") or ""),
        "side": str(ex.get("side") or "").upper(),
        "order_type": "limit",
        "limit_price": px,
        "qty": qty,
        "filled_qty": qty,
        "filled_price": px,
        "filled_amount": round(float(ex.get("amount") or (px * qty)), 2),
        "fee": round(float(ex.get("fee") or 0.0), 2),
        "status": "FILLED",
        "kind": str(ex.get("side") or "").upper(),
        "source": "manual",
        "created_at": created,
        "closed_at": created,
        "matched_bar": created,
        "note": str(ex.get("reason") or ex.get("tag") or ""),
    }


def _pending_to_paper_order(po: dict[str, Any]) -> dict[str, Any]:
    d8 = norm_date8(po.get("trade_date")) or today8()
    iso = date8_to_iso(d8)
    ts_raw = str(po.get("created_at") or "")
    created = ts_raw if len(ts_raw) >= 19 else f"{iso} 09:30:00"
    oid = str(po.get("order_id") or "")
    return {
        "paper_order_id": oid,
        "order_id": oid,
        "ts_code": str(po.get("ts_code") or ""),
        "code": str(po.get("ts_code") or ""),
        "name": str(po.get("name") or ""),
        "side": str(po.get("side") or "").upper(),
        "order_type": str(po.get("order_type") or "limit"),
        "limit_price": float(po.get("price") or 0.0),
        "qty": int(po.get("qty") or 0),
        "filled_qty": int(po.get("filled_qty") or 0),
        "filled_price": float(po.get("filled_price") or 0.0),
        "fee": 0.0,
        "status": str(po.get("status") or "REPORTED"),
        "source": str(po.get("source") or "manual"),
        "created_at": created,
        "note": str(po.get("note") or ""),
    }


def _cond_to_paper_cond(co: dict[str, Any], cur_d8: str, avail_map: dict[str, int]) -> dict[str, Any]:
    code = normalize_ts_code(str(co.get("ts_code") or co.get("code") or ""))
    ctype = str(co.get("type") or "stop_loss")
    default_side, default_label = _COND_LABELS.get(ctype, ("SELL", ctype))
    side = str(co.get("side") or default_side or "SELL").upper()
    days_left = None
    vu = norm_date8(co.get("valid_until"))
    if vu and cur_d8:
        try:
            d1 = _dt.datetime.strptime(vu, "%Y%m%d").date()
            d0 = _dt.datetime.strptime(cur_d8, "%Y%m%d").date()
            days_left = (d1 - d0).days
        except ValueError:
            days_left = None
    t1_locked = bool(side == "SELL" and avail_map.get(code, 0) <= 0)
    return {
        "cond_id": str(co.get("cond_id") or co.get("id") or ""),
        "code": code,
        "ts_code": code,
        "name": str(co.get("name") or ""),
        "type": ctype,
        "label": str(co.get("label") or default_label),
        "side": side,
        "qty": int(co.get("qty") or 0),
        "order_type": str(co.get("order_type") or "market"),
        "limit_price": co.get("limit_price"),
        "status": str(co.get("status") or "ACTIVE"),
        "trigger": {
            "price": co.get("trigger_price"),
            "pct": co.get("trail_pct") if co.get("trail_pct") is not None else co.get("pct"),
            "amount": co.get("amount"),
            "at": co.get("at"),
        },
        "trigger_price": co.get("trigger_price"),
        "trail_pct": co.get("trail_pct"),
        "created_at": str(co.get("created_at") or now_str()),
        "closed_at": co.get("closed_at") or co.get("triggered_at"),
        "valid_until": vu or None,
        "days_left": days_left,
        "long_term": bool(co.get("long_term", False)),
        "expiring": bool(days_left is not None and days_left <= 3),
        "t1_locked": t1_locked,
        "note": str(co.get("note") or ""),
    }


class _SimBrokerShim:
    """兼容 paper/backend.py 中 `svc.broker.load_trades()` 与 `svc.broker.load_account()`。"""

    def __init__(self, adapter: "SimPaperServiceAdapter") -> None:
        self._adapter = adapter

    def load_trades(self) -> list[dict[str, Any]]:
        st = self._adapter._state()
        execs = self._adapter.store.load_executions(self._adapter.uid)
        out = [_exec_to_paper_trade(e) for e in execs]
        for po in (st.get("pending_orders") or []):
            if isinstance(po, dict):
                out.append(_pending_to_paper_order(po))
        return out

    def load_account(self) -> dict[str, Any]:
        return self._adapter.account()


class SimPaperServiceAdapter:
    """兼容 PaperOrderService 全公开方法的 sim 多宇宙适配器。"""

    def __init__(
        self,
        store: SimStore,
        md: SimMarketData,
        ctx: Any,
        *,
        uid: str,
        is_replay_mode: bool = False,
    ) -> None:
        self.store = store
        self.md = md
        self.ctx = ctx
        self.uid = uid
        self.is_replay_mode = bool(is_replay_mode)
        self.state_dir = str(store.universe_dir(uid))
        self.signal_provider = None
        self._default_sess_fn = self._default_session_ok
        self._session_ok = self._default_sess_fn
        self._place_lock = universe_lock(uid)
        self.broker = _SimBrokerShim(self)

    def _default_session_ok(self) -> bool:
        return self._session_status()[0]

    def _session_status(self, state: dict[str, Any] | None = None) -> tuple[bool, str]:
        if self._session_ok is not self._default_sess_fn:
            ok = bool(self._session_ok())
            return ok, ("交易时段" if ok else "非交易时段")
        if self.is_replay_mode:
            st = state if isinstance(state, dict) else self._state()
            d8, hms = self._cur_date_time(st)
            return is_trading_session(hms, d8)
        return live_session_status(self.ctx)

    def _state(self) -> dict[str, Any]:
        st = self.store.get_universe(self.uid)
        if st is None:
            if self.uid == DEFAULT_LIVE_UID:
                return ensure_live_universe(self.store)
            raise SimPaperOrderError(f"模拟宇宙不存在：{self.uid}", "invalid", 404)
        return st

    def _cur_date_time(self, state: dict[str, Any]) -> tuple[str, str]:
        if self.is_replay_mode:
            sim_ctx = get_sim_context()
            d8 = norm_date8(sim_ctx.as_of_date) or norm_date8(state.get("trade_date")) or today8()
            hms = str(sim_ctx.as_of_time or state.get("sim_time") or "15:00:00")
            return d8, hms
        cur = _matching.now_beijing()
        return cur.strftime("%Y%m%d"), cur.strftime("%H:%M:%S")

    # ------------------------------------------------------------ 通用状态读口

    def trade_mode(self) -> str:
        return "paper"

    def live_order_enabled(self) -> bool:
        return False

    def account(self) -> dict[str, Any]:
        if not self.is_replay_mode:
            with universe_lock(self.uid):
                st = self._state()
                d8, hms = self._cur_date_time(st)
                if ensure_live_date_rolled(st, d8, hms) is not None:
                    st = self.store.save_universe(st)
                    sync_paper_account_mirror(self.store, st)
                return _state_to_paper_account_dict(st, trade_date=d8)
        st = self._state()
        d8, _ = self._cur_date_time(st)
        return _state_to_paper_account_dict(st, trade_date=d8)

    def cash(self) -> float:
        return round(float(self._state().get("cash") or 0.0), 2)

    def frozen_cash(self) -> float:
        st = self._state()
        total = 0.0
        for po in (st.get("pending_orders") or []):
            if isinstance(po, dict) and str(po.get("side") or "").upper() == "BUY":
                rem = max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))
                total += float(po.get("price") or 0.0) * rem
        return round(max(total, float(st.get("frozen_cash") or 0.0)), 2)

    def available_cash(self) -> float:
        return round(max(0.0, self.cash() - self.frozen_cash()), 2)

    def position(self, code: str) -> dict[str, Any]:
        ts = normalize_ts_code(code)
        return (self.account().get("positions") or {}).get(ts) or {}

    def frozen_qty(self, code: str) -> int:
        ts = normalize_ts_code(code)
        st = self._state()
        pos = (st.get("positions") or {}).get(ts)
        f_pos = int(pos.get("frozen_qty") or 0) if isinstance(pos, dict) else 0
        f_po = sum(
            max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))
            for po in (st.get("pending_orders") or [])
            if isinstance(po, dict)
            and str(po.get("side") or "").upper() == "SELL"
            and normalize_ts_code(str(po.get("ts_code") or "")) == ts
        )
        return max(f_pos, f_po)

    def bought_today(self, code: str) -> int:
        ts = normalize_ts_code(code)
        st = self._state()
        d8, _ = self._cur_date_time(st)
        total = 0
        for ex in self.store.load_executions(self.uid, ts_code=ts):
            if str(ex.get("side") or "").upper() == "BUY" and norm_date8(ex.get("trade_date")) == d8:
                total += int(ex.get("qty") or 0)
        return total

    def available_qty(self, code: str) -> int:
        ts = normalize_ts_code(code)
        st = self._state()
        d8, _ = self._cur_date_time(st)
        pos = (st.get("positions") or {}).get(ts)
        return compute_available_qty(pos, d8, ts, state=st)

    def account_view(self) -> dict[str, Any]:
        acct = self.account()
        cash = float(acct.get("cash") or 0.0)
        mv = sum(
            int(p.get("qty") or 0) * float(p.get("cost_price") or 0.0)
            for p in (acct.get("positions") or {}).values()
            if isinstance(p, dict)
        )
        return {
            "available_cash": self.available_cash(),
            "total_asset": round(cash + mv, 2),
            "frozen_cash": self.frozen_cash(),
            "positions": acct.get("positions") or {},
            "updated_at": acct.get("updated_at") or now_str(),
        }

    def list_orders(self, day: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        if not self.is_replay_mode:
            with universe_lock(self.uid):
                st = self._state()
                cur_d8, hms = self._cur_date_time(st)
                if ensure_live_date_rolled(st, cur_d8, hms) is not None:
                    st = self.store.save_universe(st)
                    sync_paper_account_mirror(self.store, st)
        else:
            st = self._state()
            cur_d8, _ = self._cur_date_time(st)
        target_d8 = norm_date8(day) or cur_d8
        rows = [
            r for r in self.broker.load_trades()
            if norm_date8(str(r.get("created_at") or "")[:10]) == target_d8
        ]
        rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        return rows[: max(1, int(limit))]

    def list_conditions(self, code: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        st = self._state()
        d8, _ = self._cur_date_time(st)
        want_code = normalize_ts_code(code) if code else ""
        avail_map = {
            c: compute_available_qty(p, d8, c)
            for c, p in (st.get("positions") or {}).items()
            if isinstance(p, dict)
        }
        out: list[dict[str, Any]] = []
        for co in (st.get("cond_orders") or []):
            if not isinstance(co, dict):
                continue
            item = _cond_to_paper_cond(co, d8, avail_map)
            if want_code and item["code"] != want_code:
                continue
            if status and str(item["status"]).upper() != str(status).upper():
                continue
            out.append(item)
        out.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        return out

    # ------------------------------------------------------------ 行情三件套

    def quote_for(self, ts_code: str) -> dict[str, Any]:
        ts = normalize_ts_code(ts_code)
        if not ts:
            return {}
        if self.is_replay_mode:
            st = self._state()
            d8, hms = self._cur_date_time(st)
            pack = self.md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=15, adjust="raw")
            last = pack.get("last_price")
            if last is None or float(last) <= 0:
                return {}
            pre = pack.get("prev_close")
            tbar = pack.get("today_bar") or {}
            px = float(last)
            return {
                "code": ts,
                "last": px,
                "price": px,
                "pre_close": pre,
                "prev_close": pre,
                "high": tbar.get("high") or px,
                "low": tbar.get("low") or px,
                "limit_up": pack.get("limit_up"),
                "limit_down": pack.get("limit_down"),
                "quote_time": hms,
                "fresh": True,
                "src": "sim:replay",
            }
        quotes_mod = getattr(self.ctx, "quotes", None)
        if quotes_mod is not None and hasattr(quotes_mod, "order_quote"):
            try:
                q = quotes_mod.order_quote(ts)
                if isinstance(q, dict) and q.get("last"):
                    return q
            except Exception:  # noqa: BLE001
                pass
        return {}

    def quote_map(self, codes: Iterable[str]) -> dict[str, dict[str, Any]]:
        if isinstance(codes, str):
            codes = [codes]
        out: dict[str, dict[str, Any]] = {}
        for c in codes or ():
            k = str(c or "").strip()
            if not k:
                continue
            q = self.quote_for(k)
            if isinstance(q, dict) and q:
                out[k] = q
        return out

    def valuation_quote_map(self, codes: Iterable[str]) -> dict[str, dict[str, Any]]:
        return self.quote_map(codes)

    # ------------------------------------------------------------ 下单 / 撤单 / 条件单

    def _sync_frozen_fields(self, st: dict[str, Any]) -> None:
        sync_frozen_fields(st)

    def place(
        self,
        code: str,
        side: str,
        qty: int,
        price: float | None = None,
        order_type: str = "limit",
        quote: dict[str, Any] | None = None,
        source: str = "manual",
        name: str = "",
        note: str = "",
        meta: dict[str, Any] | None = None,
        allow_off_hours: bool = False,
        allow_duplicate: bool = False,
    ) -> dict[str, Any]:
        ts = normalize_ts_code(code)
        if not ts or "." not in ts:
            raise SimPaperOrderError(f"非法证券代码：{code!r}", "invalid", 422)
        side_u = str(side or "").upper()
        if side_u not in ("BUY", "SELL"):
            raise SimPaperOrderError(f"非法方向：{side!r}", "invalid", 422)
        try:
            qty_i = int(qty)
        except (TypeError, ValueError):
            raise SimPaperOrderError(f"非法数量：{qty!r}", "invalid", 422) from None
        otype = str(order_type or "limit").lower()
        if otype not in ("limit", "market"):
            raise SimPaperOrderError(f"非法委托方式：{order_type!r}", "invalid", 422)

        allow_dup = bool(allow_duplicate) or bool((meta or {}).get("allow_duplicate", False))

        with universe_lock(self.uid):
            if self.is_replay_mode:
                _replay.sync_fast_state_to_disk(self.store, self.uid)
            st = self._state()
            d8, hms = self._cur_date_time(st)
            if not self.is_replay_mode and ensure_live_date_rolled(st, d8, hms) is not None:
                st = self.store.save_universe(st)
                sync_paper_account_mirror(self.store, st)

            if not allow_dup and has_duplicate_active_order(st, ts, side_u, otype, price):
                raise SimPaperOrderError(
                    f"已存在相同标的({ts})、方向({side_u})与委托价({price})的活跃挂单，防止重复下单",
                    "duplicate_active_order",
                    409,
                )

            in_sess, sess_msg = (True, "allow_off_hours") if allow_off_hours else self._session_status(st)

            nm = str(name or self.md.get_stock_name(ts) or ts)
            order_id = f"sim_{d8}_{uuid.uuid4().hex[:8]}"
            ts_str = f"{date8_to_iso(d8)} {hms}"
            order_req: dict[str, Any] = {
                "order_id": order_id,
                "ts_code": ts,
                "name": nm,
                "side": side_u,
                "qty": qty_i,
                "order_type": otype,
                "price": price,
                "trade_date": d8,
                "ts": ts_str,
                "tag": str((meta or {}).get("logic_tag") or ""),
                "logic_tag": str((meta or {}).get("logic_tag") or ""),
                "mood_tag": str((meta or {}).get("mood_tag") or ""),
                "stop_loss_1r": (meta or {}).get("stop_loss_1r"),
            }

            q5: dict[str, Any] | None = None
            bar_in: dict[str, Any] | None = None
            prev_close: float | None = None

            if self.is_replay_mode:
                pack = self.md.get_bars_with_intraday_synthesis(
                    ts, d8, hms, limit=5, adjust="raw", session_id=self.uid
                )
                prev_close = pack.get("prev_close")
                bar_in = build_spot_bar_from_pack(pack, hms, prev_close=prev_close, ts_code=ts, name=nm)
                if bar_in is None and isinstance(quote, dict) and quote.get("last"):
                    q5 = self._normalize_quote5(quote)
                    prev_close = prev_close or q5.get("prev_close")
                if bar_in is None and q5 is None and (in_sess or otype == "market"):
                    raise SimPaperOrderError(f"回放日 {d8} 无可用行情", "no_quote", 503)
            else:
                q_src = quote if (isinstance(quote, dict) and quote.get("last")) else self.quote_for(ts)
                if not isinstance(q_src, dict) or not q_src.get("last"):
                    raise SimPaperOrderError("没有可用实时价（行情不可达），已拒绝", "no_quote", 503)
                q5 = self._normalize_quote5(q_src)
                prev_close = q5.get("prev_close")

            execution, match_res = execute_order(
                st,
                order_req,
                quote5=q5,
                bar=bar_in,
                prev_close=prev_close,
                as_of_time=hms,
                as_of_date=d8,
                enforce_session=True,
                session_ok=in_sess,
                session_reason=sess_msg,
                allow_off_hours=allow_off_hours,
            )
            status = str(match_res.get("status") or "REJECTED")
            if status == "REJECTED":
                code_err = str(match_res.get("code") or "rejected").lower()
                if code_err == "off_hours_market_rejected":
                    code_err = "closed"
                http_st = 422 if code_err in ("invalid_lot_size", "invalid_price", "price_out_of_limit", "insufficient_cash", "insufficient_t1_available", "invalid_qty") else 409
                raise SimPaperOrderError(str(match_res.get("reason") or "委托被拒"), code_err, http_st)

            warnings: list[str] = []
            if execution is not None:
                self.store.append_execution(self.uid, execution)
                self.store.append_decision(self.uid, {
                    "order_id": order_id,
                    "trade_date": d8,
                    "ts": ts_str,
                    "action": side_u,
                    "ts_code": ts,
                    "logic_tag": order_req["logic_tag"],
                    "mood_tag": order_req["mood_tag"],
                    "stop_loss_1r": order_req["stop_loss_1r"],
                    "note": str(note or ""),
                })
                order_out = _exec_to_paper_trade(execution)
                order_out["order_type"] = otype
                if otype == "limit" and price is not None:
                    order_out["limit_price"] = round_price(float(price), ts)
                rem_qty = int(match_res.get("remaining_qty") or 0)
                if status == "PARTIAL" and otype == "limit" and rem_qty > 0:
                    po_rem = {
                        "order_id": order_id,
                        "ts_code": ts,
                        "name": nm,
                        "side": side_u,
                        "qty": qty_i,
                        "filled_qty": int(execution["qty"]),
                        "filled_price": float(execution["price"]),
                        "price": round_price(float(price or execution["price"]), ts),
                        "order_type": otype,
                        "trade_date": d8,
                        "created_at": ts_str,
                        "status": "PARTIAL",
                        "tif": "DAY",
                        "source": source,
                        "note": str(note or ""),
                    }
                    st.setdefault("pending_orders", []).append(po_rem)
                    self._sync_frozen_fields(st)
                    order_out["status"] = "PARTIAL"
                    order_out["qty"] = qty_i
                    order_out["filled_qty"] = int(execution["qty"])
                    warnings.append(f"部分成交 {execution['qty']}/{qty_i} 股，剩余 {rem_qty} 股已挂单排队")
                elif status == "PARTIAL":
                    warnings.append(f"部分成交 {execution['qty']} 股（单 Bar 流动性占比上限）")
            else:
                # PENDING 挂单
                fallback_px = float(
                    (q5 or {}).get("last")
                    or (bar_in or {}).get("close")
                    or prev_close
                    or 0.0
                )
                po = {
                    "order_id": order_id,
                    "ts_code": ts,
                    "name": nm,
                    "side": side_u,
                    "qty": qty_i,
                    "filled_qty": 0,
                    "price": round_price(float(price if price is not None else fallback_px), ts),
                    "order_type": otype,
                    "trade_date": d8,
                    "created_at": ts_str,
                    "status": "REPORTED",
                    "tif": "DAY",
                    "source": source,
                    "note": str(note or ""),
                }
                st.setdefault("pending_orders", []).append(po)
                self._sync_frozen_fields(st)
                order_out = _pending_to_paper_order(po)
                warnings.append(f"已挂单：{match_res.get('reason') or '等待价格触及成交'}")

            st = self.store.save_universe(st)
            if self.is_replay_mode:
                _replay.invalidate_fast_state(self.uid)
            else:
                _ensure_feed_codes(self.ctx, [ts])
            sync_paper_account_mirror(self.store, st)
            return {"order": order_out, "warnings": warnings, "account": self.account_view()}

    @staticmethod
    def _normalize_quote5(q: dict[str, Any]) -> dict[str, Any]:
        last = float(q.get("last") or q.get("price") or 0.0)
        out: dict[str, Any] = {
            "last": last,
            "prev_close": q.get("pre_close") or q.get("prev_close"),
        }
        if q.get("open") is not None:
            out["open"] = q.get("open")
        if "fresh" in q:
            out["fresh"] = q.get("fresh")
        if q.get("limit_up") is not None:
            out["limit_up"] = q.get("limit_up")
        if q.get("limit_down") is not None:
            out["limit_down"] = q.get("limit_down")
        if q.get("vol_unit") is not None:
            out["vol_unit"] = q.get("vol_unit")

        # 保留完整五档 asks / bids 结构及空侧标记（供 ashare_matching.match_order_book 逐档 VWAP 吃单与封板识别）
        if "asks" in q and isinstance(q.get("asks"), list):
            norm_asks: list[dict[str, Any]] = []
            for lv in (q.get("asks") or [])[:5]:
                if not isinstance(lv, dict):
                    continue
                px = float(lv.get("price") if "price" in lv else (lv.get("p") or 0.0))
                if px <= 0:
                    continue
                if "vol_shares" in lv:
                    vs = lv.get("vol_shares")
                    if vs is not None and float(vs) <= 0:
                        continue
                    norm_asks.append({"price": px, "vol_shares": vs})
                else:
                    v_key = "vol" if "vol" in lv else ("volume" if "volume" in lv else ("v" if "v" in lv else None))
                    if v_key is None:
                        norm_asks.append({"price": px})
                    else:
                        vv = lv.get(v_key)
                        if vv is not None and float(vv) <= 0:
                            continue
                        norm_asks.append({"price": px, "vol": vv})
            out["asks"] = norm_asks
            if norm_asks:
                out["ask1_p"] = norm_asks[0]["price"]
                if norm_asks[0].get("vol") is not None:
                    out["ask1_v"] = norm_asks[0]["vol"]
            else:
                out["ask1_p"] = 0.0
                out["ask1_v"] = 0.0
        else:
            for idx in range(1, 6):
                for k in (f"ask{idx}_p", f"ask{idx}", f"a{idx}_p", f"ask{idx}_v", f"ask{idx}_vol", f"a{idx}_v", f"ask{idx}_shares"):
                    if k in q:
                        out[k] = q[k]
            if "ask1_p" not in out and "ask1" not in out and "a1_p" not in out:
                out["ask1_p"] = last

        if "bids" in q and isinstance(q.get("bids"), list):
            norm_bids: list[dict[str, Any]] = []
            for lv in (q.get("bids") or [])[:5]:
                if not isinstance(lv, dict):
                    continue
                px = float(lv.get("price") if "price" in lv else (lv.get("p") or 0.0))
                if px <= 0:
                    continue
                if "vol_shares" in lv:
                    vs = lv.get("vol_shares")
                    if vs is not None and float(vs) <= 0:
                        continue
                    norm_bids.append({"price": px, "vol_shares": vs})
                else:
                    v_key = "vol" if "vol" in lv else ("volume" if "volume" in lv else ("v" if "v" in lv else None))
                    if v_key is None:
                        norm_bids.append({"price": px})
                    else:
                        vv = lv.get(v_key)
                        if vv is not None and float(vv) <= 0:
                            continue
                        norm_bids.append({"price": px, "vol": vv})
            out["bids"] = norm_bids
            if norm_bids:
                out["bid1_p"] = norm_bids[0]["price"]
                if norm_bids[0].get("vol") is not None:
                    out["bid1_v"] = norm_bids[0]["vol"]
            else:
                out["bid1_p"] = 0.0
                out["bid1_v"] = 0.0
        else:
            for idx in range(1, 6):
                for k in (f"bid{idx}_p", f"bid{idx}", f"b{idx}_p", f"bid{idx}_v", f"bid{idx}_vol", f"b{idx}_v", f"bid{idx}_shares"):
                    if k in q:
                        out[k] = q[k]
            if "bid1_p" not in out and "bid1" not in out and "b1_p" not in out:
                out["bid1_p"] = last

        return out

    def cancel_order(self, order_id: str) -> dict[str, Any]:
        oid = str(order_id or "").strip()
        if not oid:
            raise SimPaperOrderError("缺少委托号", "invalid", 422)
        with universe_lock(self.uid):
            if self.is_replay_mode:
                _replay.sync_fast_state_to_disk(self.store, self.uid)
            st = self._state()
            pend = list(st.get("pending_orders") or [])
            idx = next((i for i, o in enumerate(pend) if isinstance(o, dict) and str(o.get("order_id") or "") == oid), None)
            if idx is None:
                # 检查是否已成交
                if any(str(e.get("order_id") or "") == oid for e in self.store.load_executions(self.uid)):
                    raise SimPaperOrderError("该委托已成交，不能撤", "invalid", 409)
                raise SimPaperOrderError(f"委托不存在：{oid}", "invalid", 404)
            target_ord = pend[idx]
            mode_str = str(st.get("mode") or "live_paper")
            if mode_str in ("live_paper", "tm_campaign"):
                t_code = str(target_ord.get("ts_code") or "")
                if self.is_replay_mode:
                    d8, hms = self._cur_date_time(st)
                    ok_cancel, cancel_reason = can_cancel_order(hms, d8, ts_code=t_code)
                else:
                    ok_cancel, cancel_reason = live_can_cancel_status(self.ctx, ts_code=t_code)
                if not ok_cancel:
                    raise SimPaperOrderError(
                        cancel_reason or "集合竞价不可撤期（09:20–09:25 / 14:57–15:00），禁止撤单",
                        "cancel_locked",
                        409,
                    )
            removed = pend.pop(idx)
            st["pending_orders"] = pend
            self._sync_frozen_fields(st)
            st = self.store.save_universe(st)
            if self.is_replay_mode:
                _replay.invalidate_fast_state(self.uid)
            sync_paper_account_mirror(self.store, st)
            self.store.append_decision(self.uid, {
                "order_id": oid,
                "trade_date": str(st.get("trade_date") or today8()),
                "action": "CANCEL",
                "ts_code": str(removed.get("ts_code") or ""),
                "note": "撤单",
            })
            return {"order_id": oid, "status": "CANCELLED"}

    def add_condition(
        self,
        code: str,
        ctype: str,
        qty: int,
        trigger_price: float | None = None,
        pct: float | None = None,
        amount: float | None = None,
        order_type: str = "market",
        limit_price: float | None = None,
        side: str | None = None,
        at: str | None = None,
        valid_until: str | None = None,
        group: str | None = None,
        confirm_count: int = 1,
        buffer_atr: float | None = None,
        signal: str | None = None,
        target: str | None = None,
        tol: float | None = None,
        quote: dict[str, Any] | None = None,
        name: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        ts = normalize_ts_code(code)
        if not ts:
            raise SimPaperOrderError(f"非法证券代码：{code!r}", "invalid", 422)
        if int(qty or 0) <= 0:
            raise SimPaperOrderError("条件单数量必须大于 0", "invalid", 422)
        default_side, default_label = _COND_LABELS.get(str(ctype or ""), ("SELL", str(ctype or "")))
        side_u = str(side or default_side or "SELL").upper()
        with universe_lock(self.uid):
            if self.is_replay_mode:
                _replay.sync_fast_state_to_disk(self.store, self.uid)
            st = self._state()
            d8, hms = self._cur_date_time(st)
            cid = f"cond_{d8}_{uuid.uuid4().hex[:8]}"
            rec = {
                "cond_id": cid,
                "id": cid,
                "ts_code": ts,
                "code": ts,
                "name": str(name or self.md.get_stock_name(ts) or ts),
                "type": str(ctype),
                "label": default_label,
                "side": side_u,
                "qty": int(qty),
                "trigger_price": float(trigger_price) if trigger_price is not None else None,
                "trail_pct": float(pct) if pct is not None else None,
                "pct": float(pct) if pct is not None else None,
                "amount": float(amount) if amount is not None else None,
                "order_type": str(order_type or "market"),
                "limit_price": float(limit_price) if limit_price is not None else None,
                "at": at,
                "valid_until": norm_date8(valid_until) if valid_until else None,
                "status": "ACTIVE",
                "created_at": f"{date8_to_iso(d8)} {hms}",
                "note": str(note or ""),
            }
            st.setdefault("cond_orders", []).append(rec)
            self.store.save_universe(st)
            if self.is_replay_mode:
                _replay.invalidate_fast_state(self.uid)
            else:
                _ensure_feed_codes(self.ctx, [ts])
            avail_map = {ts: self.available_qty(ts)}
            return _cond_to_paper_cond(rec, d8, avail_map)

    def cancel_condition(self, cond_id: str) -> dict[str, Any]:
        cid = str(cond_id or "").strip()
        with universe_lock(self.uid):
            if self.is_replay_mode:
                _replay.sync_fast_state_to_disk(self.store, self.uid)
            st = self._state()
            d8, hms = self._cur_date_time(st)
            target = None
            for co in (st.get("cond_orders") or []):
                if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == cid:
                    if str(co.get("status") or "").upper() != "ACTIVE":
                        raise SimPaperOrderError(f"条件单已是终态（{co.get('status')}）", "invalid", 409)
                    co["status"] = "CANCELLED"
                    co["closed_at"] = f"{date8_to_iso(d8)} {hms}"
                    target = co
                    break
            if target is None:
                raise SimPaperOrderError(f"条件单不存在：{cid}", "invalid", 404)
            self.store.save_universe(st)
            if self.is_replay_mode:
                _replay.invalidate_fast_state(self.uid)
            return _cond_to_paper_cond(target, d8, {})

    def evaluate(self, quotes: dict[str, dict[str, Any]], force: bool = False) -> dict[str, Any]:
        with universe_lock(self.uid):
            if self.is_replay_mode:
                _replay.sync_fast_state_to_disk(self.store, self.uid)
            st = self._state()
            d8, hms = self._cur_date_time(st)
            if not self.is_replay_mode and ensure_live_date_rolled(st, d8, hms) is not None:
                st = self.store.save_universe(st)
                sync_paper_account_mirror(self.store, st)
            if not force:
                in_sess, _ = self._session_status(st)
                if not in_sess:
                    return {"triggered": [], "cancelled": [], "expired": [], "skipped": "closed"}
            active = [
                co for co in (st.get("cond_orders") or [])
                if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE"
            ]
            if not active or not isinstance(quotes, dict):
                return {"triggered": [], "cancelled": [], "expired": []}
            triggered = evaluate_cond_orders(active, quotes, state=st)
            expired_ids = [
                str(co.get("cond_id") or co.get("id") or "")
                for co in active
                if str(co.get("status") or "").upper() == "EXPIRED"
            ]
            if expired_ids:
                st = self.store.save_universe(st)
                if self.is_replay_mode:
                    _replay.invalidate_fast_state(self.uid)
            done_list: list[dict[str, Any]] = []
            for item in triggered:
                if item.get("t1_blocked"):
                    continue
                code = item["ts_code"]
                q = quotes.get(code) or {}
                if not force and isinstance(q, dict) and q.get("fresh") is False:
                    continue
                c_otype = str(item.get("order_type") or "market").strip().lower()
                if c_otype not in ("limit", "market"):
                    c_otype = "market"
                c_lp = item.get("limit_price")
                if c_otype == "limit" and (c_lp is None or float(c_lp) <= 0):
                    c_lp = item.get("trigger_price")
                try:
                    res = self.place(
                        code,
                        item["side"],
                        int(item.get("qty") or 0),
                        price=float(c_lp) if (c_otype == "limit" and c_lp is not None) else None,
                        order_type=c_otype,
                        quote=q,
                        source="conditional",
                        note=item.get("detail") or "",
                        allow_off_hours=force,
                    )
                    st2 = self._state()
                    for co in (st2.get("cond_orders") or []):
                        if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == item["cond_id"]:
                            co["status"] = "TRIGGERED"
                            co["closed_at"] = f"{date8_to_iso(d8)} {hms}"
                    self.store.save_universe(st2)
                    if self.is_replay_mode:
                        _replay.invalidate_fast_state(self.uid)
                    done_list.append({"cond_id": item["cond_id"], "code": code, "order": res.get("order")})
                except Exception:  # noqa: BLE001
                    continue
            return {"triggered": done_list, "cancelled": [], "expired": expired_ids}

    def match_pending(
        self,
        quotes: dict[str, dict[str, Any]],
        only_sources: tuple[str, ...] = ("manual", "conditional"),
    ) -> list[dict[str, Any]]:
        with universe_lock(self.uid):
            if self.is_replay_mode:
                _replay.sync_fast_state_to_disk(self.store, self.uid)
            st = self._state()
            d8, hms = self._cur_date_time(st)
            if not self.is_replay_mode and ensure_live_date_rolled(st, d8, hms) is not None:
                st = self.store.save_universe(st)
                sync_paper_account_mirror(self.store, st)
            in_sess, sess_msg = self._session_status(st)
            if not in_sess:
                return []
            ts_str = f"{date8_to_iso(d8)} {hms}"
            filled: list[dict[str, Any]] = []
            pend_all = [po for po in list(st.get("pending_orders") or []) if isinstance(po, dict)]
            keep: list[dict[str, Any]] = []
            changed = False
            for idx, po in enumerate(pend_all):
                src = str(po.get("source") or "manual")
                if only_sources and src not in only_sources:
                    keep.append(po)
                    continue
                rem_qty = max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))
                if rem_qty <= 0:
                    changed = True
                    continue
                code = normalize_ts_code(str(po.get("ts_code") or ""))
                q = (quotes or {}).get(code)
                if not isinstance(q, dict) or not q.get("last") or q.get("fresh") is False:
                    keep.append(po)
                    continue
                q5 = self._normalize_quote5(q)
                # 仅排除本笔挂单自身的冻结占位，保留其他挂单冻结防止资金/股数冲突
                st["pending_orders"] = keep + pend_all[idx + 1:]
                self._sync_frozen_fields(st)
                req = {**po, "qty": rem_qty, "trade_date": d8, "ts": ts_str, "_pending_recheck": True}
                ex, res = execute_order(
                    st,
                    req,
                    quote5=q5,
                    prev_close=q5.get("prev_close"),
                    as_of_time=hms,
                    as_of_date=d8,
                    enforce_session=True,
                    session_ok=in_sess,
                    session_reason=sess_msg,
                )
                if ex is not None:
                    self.store.append_execution(self.uid, ex)
                    filled.append({"order_id": po.get("order_id"), "code": code, "filled_price": ex["price"], "qty": ex["qty"]})
                    changed = True
                    prev_fq = int(po.get("filled_qty") or 0)
                    prev_fp = float(po.get("filled_price") or 0.0)
                    cur_fq = int(ex["qty"])
                    cur_fp = float(ex["price"])
                    new_filled = prev_fq + cur_fq
                    vwap_fp = round_price((prev_fq * prev_fp + cur_fq * cur_fp) / new_filled, code) if new_filled > 0 else cur_fp
                    if new_filled < int(po.get("qty") or 0):
                        upd = dict(po)
                        upd["filled_qty"] = new_filled
                        upd["filled_price"] = vwap_fp
                        upd["status"] = "PARTIAL"
                        keep.append(upd)
                else:
                    keep.append(po)
            st["pending_orders"] = keep
            self._sync_frozen_fields(st)
            if changed:
                st = self.store.save_universe(st)
                if self.is_replay_mode:
                    _replay.invalidate_fast_state(self.uid)
                sync_paper_account_mirror(self.store, st)
            return filled

    def maybe_drive_pending(self, throttle_s: float = 2.0) -> dict[str, Any]:
        """便携版无后台推送时轮询兜底：节流拉取挂单/条件单标的实时行情并驱动 on_quotes。"""
        if self.is_replay_mode:
            return {"driven": False, "reason": "replay"}
        now_m = time.monotonic()
        with _DRIVE_LOCK:
            last_m = _LAST_DRIVE_TS.get(self.uid, 0.0)
            if throttle_s > 0 and (now_m - last_m) < float(throttle_s):
                return {"driven": False, "reason": "throttled"}
            _LAST_DRIVE_TS[self.uid] = now_m
        try:
            st = self._state()
            codes: set[str] = set()
            for po in (st.get("pending_orders") or []):
                if isinstance(po, dict) and po.get("ts_code"):
                    codes.add(normalize_ts_code(str(po["ts_code"])))
            for co in (st.get("cond_orders") or []):
                if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE" and (co.get("ts_code") or co.get("code")):
                    codes.add(normalize_ts_code(str(co.get("ts_code") or co.get("code") or "")))
            if not codes:
                return {"driven": False, "reason": "idle"}
            q_map = self.quote_map(sorted(codes))
            if q_map:
                self.on_quotes(q_map)
            return {"driven": True, "codes": sorted(codes)}
        except Exception:  # noqa: BLE001
            return {"driven": False, "reason": "error"}

    def wanted_codes(self) -> list[str]:
        st = self._state()
        codes: set[str] = set()
        for c, p in (st.get("positions") or {}).items():
            if isinstance(p, dict) and int(p.get("qty") or 0) > 0:
                codes.add(str(c))
        for po in (st.get("pending_orders") or []):
            if isinstance(po, dict) and po.get("ts_code"):
                codes.add(str(po["ts_code"]))
        for co in (st.get("cond_orders") or []):
            if isinstance(co, dict) and str(co.get("status") or "").upper() == "ACTIVE" and co.get("ts_code"):
                codes.add(str(co["ts_code"]))
        return sorted(codes)

    def on_quotes(self, quotes: dict[str, dict[str, Any]]) -> None:
        if self.is_replay_mode or not isinstance(quotes, dict) or not quotes:
            return
        try:
            self.evaluate(quotes)
            self.match_pending(quotes)
        except Exception:  # noqa: BLE001 - feed 线程绝不抛异常
            pass


# ------------------------------------------------------------ paper.service 钩子注册与旧流水导入


def is_live_paper_takeover_enabled() -> bool:
    """实盘态是否由 sim 接管 ctx.paper：默认关闭（"0"），仅显式设为 "1" 且未设 PANEL_V2_PAPER_DIR 时开启。"""
    if os.environ.get("PANEL_V2_PAPER_DIR", "").strip():
        return False
    return os.environ.get("PANEL_V2_SIM_TAKEOVER_PAPER", "0").strip() == "1"


def register_paper_bridge(
    ctx: Any,
    store: SimStore,
    md: SimMarketData,
    *,
    fallback_hook: Callable[[], Any] | None = None,
) -> Callable[[], Any]:
    """注册 `paper.service` 钩子：回放态永远路由战役宇宙；实盘态默认回退旧 paper，显式开启方接管 live_paper。"""
    prev_hook = fallback_hook if callable(fallback_hook) else get_hook("paper.service")
    # 防止重复注册时形成自递归
    if getattr(prev_hook, "_is_sim_paper_router", False):
        prev_hook = getattr(prev_hook, "_prev_hook", None)

    def _router() -> Any:
        sim_ctx = get_sim_context()
        if is_replay():
            sid = sim_ctx.session_id
            st = store.get_universe(sid) if (sid and sid != "active" and sid != "adhoc") else None
            if st is None or st.get("mode") != "tm_campaign":
                st = store.get_active_universe("replay")
            if st is not None:
                if not (store.universe_dir(st["uid"]) / "paper_account.json").is_file():
                    sync_paper_account_mirror(store, st)
                return SimPaperServiceAdapter(store, md, ctx, uid=str(st["uid"]), is_replay_mode=True)

        # 实盘态：仅当请求头显式携带 X-Sim-Universe: <uid>（且非默认/旧 paper 标识）时路由至该实验宇宙
        req_uid = str(getattr(sim_ctx, "session_id", None) or "").strip()
        if req_uid and req_uid.lower() not in ("paper", "default", "legacy", "active", "adhoc"):
            exp_st = store.get_universe(req_uid)
            if exp_st is not None and not exp_st.get("archived"):
                if not (store.universe_dir(exp_st["uid"]) / "paper_account.json").is_file():
                    sync_paper_account_mirror(store, exp_st)
                return SimPaperServiceAdapter(store, md, ctx, uid=str(exp_st["uid"]), is_replay_mode=False)

        if is_live_paper_takeover_enabled():
            live_st = ensure_live_universe(store)
            return SimPaperServiceAdapter(store, md, ctx, uid=str(live_st["uid"]), is_replay_mode=False)

        if callable(prev_hook):
            return prev_hook()
        live_st = ensure_live_universe(store)
        return SimPaperServiceAdapter(store, md, ctx, uid=str(live_st["uid"]), is_replay_mode=False)

    _router._is_sim_paper_router = True  # type: ignore[attr-defined]
    _router._prev_hook = prev_hook  # type: ignore[attr-defined]

    reg = getattr(ctx, "register_hook", None)
    if callable(reg):
        reg("paper.service", _router)
        reg("sim.live_wanted_codes", lambda: collect_live_wanted_codes(store))
    else:
        _register_contract_hook("sim.live_wanted_codes", lambda: collect_live_wanted_codes(store))

    try:
        feed = getattr(ctx, "feed", None)
        if feed is not None:
            add_l = getattr(feed, "add_listener", None)
            if callable(add_l):
                add_l(lambda batch: dispatch_live_quotes(ctx, store, md, batch))
            ensure_fn = getattr(feed, "ensure", None)
            if callable(ensure_fn):
                wanted = collect_live_wanted_codes(store)
                if wanted:
                    ensure_fn(wanted)
    except Exception:  # noqa: BLE001 - feed 不可用时不影响插件注册
        pass

    return _router


def import_legacy_paper(
    store: SimStore,
    md: SimMarketData,
    *,
    target_uid: str | None = None,
    legacy_dir: Path | str | None = None,
    create_new: bool = False,
) -> dict[str, Any]:
    """只读导入旧 data/panel_v2/paper/paper_trades.json 历史流水到 sim 模拟盘宇宙（绝不写旧目录）。"""
    if legacy_dir is not None:
        base = Path(legacy_dir).expanduser()
    else:
        env_dir = os.environ.get("PANEL_V2_PAPER_DIR")
        base = Path(env_dir).expanduser() if env_dir else Path(_paths.PAPER_STATE_DIR)

    trades_path = base / "paper_trades.json"
    if not trades_path.is_file():
        return {
            "ok": False,
            "error": f"旧纸面流水文件不存在: {trades_path}",
            "imported_count": 0,
            "skipped_count": 0,
        }
    try:
        raw_doc = json.loads(trades_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {
            "ok": False,
            "error": f"读取旧流水失败: {exc}",
            "imported_count": 0,
            "skipped_count": 0,
        }

    trades_raw = raw_doc.get("trades", []) if isinstance(raw_doc, dict) else (raw_doc if isinstance(raw_doc, list) else [])

    # 选定目标宇宙
    if create_new:
        st = store.create_universe(
            name=f"旧模拟盘导入 {today8()}",
            mode="live_paper",
            initial_cash=DEFAULT_INITIAL_CASH,
            set_active=True,
        )
        uid = str(st["uid"])
    elif target_uid:
        st = store.get_universe(target_uid)
        if st is None:
            raise KeyError(f"目标宇宙不存在: {target_uid}")
        uid = str(st["uid"])
    else:
        st = ensure_live_universe(store)
        uid = str(st["uid"])

    existing_ids = {
        str(e.get("order_id") or "")
        for e in store.load_executions(uid)
        if isinstance(e, dict) and e.get("order_id")
    }

    # 按时间升序筛选已成交记录
    filled_rows = [
        r for r in trades_raw
        if isinstance(r, dict) and str(r.get("status") or "").upper() in ("FILLED", "PARTIAL")
    ]
    filled_rows.sort(key=lambda r: str(r.get("created_at") or r.get("matched_bar") or ""))

    imported = 0
    skipped = 0
    for tr in filled_rows:
        oid = str(tr.get("paper_order_id") or tr.get("order_id") or "")
        if oid and oid in existing_ids:
            skipped += 1
            continue
        code = normalize_ts_code(str(tr.get("ts_code") or tr.get("code") or ""))
        side = str(tr.get("side") or "").upper()
        qty = int(tr.get("filled_qty") or tr.get("qty") or 0)
        px = float(tr.get("filled_price") or tr.get("limit_price") or 0.0)
        if not code or side not in ("BUY", "SELL") or qty <= 0 or px <= 0:
            skipped += 1
            continue
        ts_str = str(tr.get("created_at") or tr.get("matched_bar") or now_str())
        d8 = norm_date8(ts_str[:10]) or today8()
        amt = round(float(tr.get("filled_amount") or (qty * px)), 2)
        fees = calc_fees(side, amt, code, st.get("config"))
        fee_val = round(float(tr.get("fee") if tr.get("fee") is not None else fees["total"]), 2)
        fees["total"] = fee_val

        # 若卖出时目标宇宙尚未持有该仓（部分历史段截取场景），跳过账本扣减仅记流水或安全入账
        order_obj = {
            "order_id": oid or f"leg_{uuid.uuid4().hex[:10]}",
            "ts": ts_str,
            "trade_date": d8,
            "ts_code": code,
            "name": str(tr.get("name") or md.get_stock_name(code) or code),
            "side": side,
            "qty": qty,
            "tag": "旧模拟盘导入",
            "logic_tag": "旧模拟盘导入",
        }
        match_obj = {
            "status": "FILLED",
            "filled_qty": qty,
            "filled_price": px,
            "amount": amt,
            "fees": fees,
            "slippage_bps": 0.0,
            "reason": "legacy_paper_import",
        }
        try:
            if side == "SELL" and code not in (st.get("positions") or {}):
                # 无前置买入记录的孤立卖单：只记流水不炸账本
                exec_rec = {
                    **order_obj,
                    "price": px,
                    "amount": amt,
                    "fee": fee_val,
                    "commission": fees["commission"],
                    "stamp_duty": fees["stamp_duty"],
                    "transfer_fee": fees["transfer_fee"],
                    "reason": "legacy_paper_import_orphan_sell",
                }
            else:
                exec_rec = apply_fill_to_state(st, order_obj, match_obj)
        except Exception:  # noqa: BLE001
            skipped += 1
            continue

        store.append_execution(uid, exec_rec)
        store.append_decision(uid, {
            "order_id": order_obj["order_id"],
            "ts": ts_str,
            "trade_date": d8,
            "action": side,
            "ts_code": code,
            "logic_tag": "旧模拟盘导入",
            "mood_tag": "冷静",
            "note": str(tr.get("note") or "从旧 paper_trades.json 只读导入"),
        })
        if oid:
            existing_ids.add(oid)
        imported += 1

    # 同步最新交易日与净值点
    eq = compute_equity(st)
    init_c = float(st.get("initial_cash") or DEFAULT_INITIAL_CASH)
    st.setdefault("equity_curve", []).append({
        "date": today8(),
        "time": now_str()[11:19],
        "equity": eq["equity"],
        "cash": eq["cash"],
        "market_value": eq["market_value"],
        "return_pct": round((eq["equity"] / init_c - 1.0) * 100.0, 2) if init_c > 0 else 0.0,
    })
    st = store.save_universe(st, backup=True)
    sync_paper_account_mirror(store, st)
    return {
        "ok": True,
        "uid": uid,
        "imported_count": imported,
        "skipped_count": skipped,
        "source_file": str(trades_path),
        "universe": st,
    }


def load_legacy_paper_executions(
    md: SimMarketData,
    *,
    legacy_dir: Path | str | None = None,
) -> dict[str, Any]:
    """只读解析旧 data/panel_v2/paper/paper_trades.json 供归因可选聚合（零写入、零副作用）。"""
    if legacy_dir is not None:
        base = Path(legacy_dir).expanduser()
    else:
        env_dir = os.environ.get("PANEL_V2_PAPER_DIR")
        base = Path(env_dir).expanduser() if env_dir else Path(_paths.PAPER_STATE_DIR)

    trades_path = base / "paper_trades.json"
    acct_path = base / "paper_account.json"
    if not trades_path.is_file():
        return {
            "available": False,
            "source_file": str(trades_path),
            "executions": [],
            "decisions": [],
            "initial_cash": DEFAULT_INITIAL_CASH,
            "cash": DEFAULT_INITIAL_CASH,
            "realized_pnl": 0.0,
        }

    try:
        raw_doc = json.loads(trades_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {
            "available": False,
            "source_file": str(trades_path),
            "executions": [],
            "decisions": [],
            "initial_cash": DEFAULT_INITIAL_CASH,
            "cash": DEFAULT_INITIAL_CASH,
            "realized_pnl": 0.0,
        }

    acct_doc: dict[str, Any] = {}
    if acct_path.is_file():
        try:
            parsed = json.loads(acct_path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                acct_doc = parsed
        except (OSError, ValueError):
            acct_doc = {}

    trades_raw = (
        raw_doc.get("trades", [])
        if isinstance(raw_doc, dict)
        else (raw_doc if isinstance(raw_doc, list) else [])
    )
    filled_rows = [
        r for r in trades_raw
        if isinstance(r, dict) and str(r.get("status") or "").upper() in ("FILLED", "PARTIAL")
    ]
    filled_rows.sort(key=lambda r: str(r.get("created_at") or r.get("matched_bar") or ""))

    execs: list[dict[str, Any]] = []
    decs: list[dict[str, Any]] = []
    for idx, tr in enumerate(filled_rows):
        code = normalize_ts_code(str(tr.get("ts_code") or tr.get("code") or ""))
        side = str(tr.get("side") or "").upper()
        qty = int(tr.get("filled_qty") or tr.get("qty") or 0)
        px = float(tr.get("filled_price") or tr.get("limit_price") or 0.0)
        if not code or side not in ("BUY", "SELL") or qty <= 0 or px <= 0:
            continue
        oid = str(tr.get("paper_order_id") or tr.get("order_id") or f"leg_{idx + 1}")
        ts_str = str(tr.get("created_at") or tr.get("matched_bar") or now_str())
        d8 = norm_date8(ts_str[:10]) or today8()
        amt = round(float(tr.get("filled_amount") or (qty * px)), 2)
        fee_val = round(float(tr.get("fee") or 0.0), 2)
        execs.append({
            "exec_id": f"leg_{oid}",
            "order_id": oid,
            "ts": ts_str,
            "trade_date": d8,
            "ts_code": code,
            "name": str(tr.get("name") or md.get_stock_name(code) or code),
            "side": side,
            "qty": qty,
            "price": px,
            "amount": amt,
            "fee": fee_val,
            "tag": "旧模拟盘",
            "logic_tag": "旧模拟盘",
            "source_uid": "paper_legacy",
            "source_mode": "legacy_paper",
        })
        decs.append({
            "order_id": oid,
            "ts": ts_str,
            "trade_date": d8,
            "action": side,
            "ts_code": code,
            "logic_tag": "旧模拟盘",
            "mood_tag": "冷静",
            "note": str(tr.get("note") or ""),
            "discipline_flags": [],
        })

    return {
        "available": True,
        "source_file": str(trades_path),
        "executions": execs,
        "decisions": decs,
        "initial_cash": round(float(acct_doc.get("initial_cash") or DEFAULT_INITIAL_CASH), 2),
        "cash": round(float(acct_doc.get("cash") or DEFAULT_INITIAL_CASH), 2),
        "realized_pnl": round(float(acct_doc.get("realized_pnl") or 0.0), 2),
    }
