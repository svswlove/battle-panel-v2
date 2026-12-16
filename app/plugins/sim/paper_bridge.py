# -*- coding: utf-8 -*-
"""app/plugins/sim/paper_bridge.py · 零破坏接管 paper.service 钩子适配器与旧流水只读导入。

双态路由：回放态路由活跃战役宇宙 tm_campaign；实盘态默认回退原 paper.service，仅显式设
PANEL_V2_SIM_TAKEOVER_PAPER="1" 且未设 PANEL_V2_PAPER_DIR 时接管至 live_paper。
合规边界：绝不 import app.plugins.paper；绝不写旧 data/panel_v2/paper/。
"""
from __future__ import annotations

import datetime as _dt
import json, os, threading, time, uuid
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from fastapi import HTTPException

from app.core import paths as _paths
from app.core.contract import (
    atomic_write_json_file, get_hook, get_sim_context, is_replay,
    register_hook as _register_contract_hook,
)
from app.plugins.sim import matching as _matching, replay as _replay
from app.plugins.sim.market_data import SimMarketData, date8_to_iso, norm_date8
from app.plugins.sim.matching import (
    apply_fill_to_state, build_spot_bar_from_pack, calc_fees, can_cancel_order,
    compute_available_qty, compute_equity, ensure_live_date_rolled, evaluate_cond_orders,
    execute_order, is_etf, is_trading_session, live_can_cancel_status, live_session_status,
    normalize_ts_code, round_price, sync_frozen_fields, universe_lock,
)
from app.plugins.sim.store import DEFAULT_INITIAL_CASH, SimStore, now_str, today8

__all__ = [
    "DEFAULT_LIVE_UID", "SimPaperOrderError", "SimPaperServiceAdapter",
    "collect_live_wanted_codes", "dispatch_live_quotes", "ensure_live_date_rolled",
    "ensure_live_universe", "has_duplicate_active_order", "import_legacy_paper",
    "is_live_paper_takeover_enabled", "load_legacy_paper_executions",
    "register_paper_bridge", "sync_paper_account_mirror",
]

DEFAULT_LIVE_UID = "live_default"
_DRIVE_LOCK = threading.Lock()
_LAST_DRIVE_TS: dict[str, float] = {}
_REJECT_422_CODES = frozenset({
    "invalid_lot_size", "invalid_price", "price_out_of_limit",
    "insufficient_cash", "insufficient_t1_available", "invalid_qty",
})
_COND_LABELS: dict[str, tuple[str, str]] = {
    "stop_loss": ("SELL", "止损卖出"), "take_profit": ("SELL", "止盈卖出"),
    "trailing_sell": ("SELL", "回落卖出"), "rebound_buy": ("BUY", "反弹买入"),
    "breakout_buy": ("BUY", "突破买入"), "time_order": ("", "定时委托"),
    "breakeven_stop": ("SELL", "保本止损"), "ma5_break": ("SELL", "破五日线卖出"),
    "signal_buy": ("BUY", "信号买入"), "ma_pullback_buy": ("BUY", "回踩均线买入"),
    "key_k_break": ("BUY", "关键K低吸"),
}

def _ensure_feed_codes(ctx: Any, codes: Iterable[str]) -> None:
    """Best-effort 通知 ctx.feed.ensure 订阅指定标的，绝不抛异常阻断下单/建条件单。"""
    if callable(ensure_fn := getattr(getattr(ctx, "feed", None), "ensure", None)):
        if clean := sorted({normalize_ts_code(str(c)) for c in (codes or ()) if str(c or "").strip()}):
            try:
                ensure_fn(clean)
            except Exception:  # noqa: BLE001
                pass

def _extract_state_codes(st: dict[str, Any], *, include_positions: bool = True, normalize: bool = True) -> set[str]:
    norm = normalize_ts_code if normalize else (lambda s: s)
    codes: set[str] = set()
    if include_positions:
        codes.update(norm(str(c)) for c, p in (st.get("positions") or {}).items() if isinstance(p, dict) and int(p.get("qty") or 0) > 0)
    codes.update(norm(str(po["ts_code"])) for po in (st.get("pending_orders") or []) if isinstance(po, dict) and po.get("ts_code"))
    codes.update(
        norm(str(rc)) for co in (st.get("cond_orders") or [])
        if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE" and (rc := co.get("ts_code") or co.get("code"))
    )
    codes.discard("")
    return codes

def _iter_live_universes(store: SimStore) -> Iterator[tuple[str, dict[str, Any]]]:
    for item in store.list_universes(mode="live_paper", include_archived=False):
        uid = str(item.get("uid") or "").strip() if isinstance(item, dict) else ""
        if uid and isinstance(st := store.get_universe(uid), dict) and not st.get("archived"):
            yield uid, st

def _calc_frozen_cash(st: dict[str, Any]) -> float:
    total = sum(
        float(po.get("price") or 0.0) * max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))
        for po in (st.get("pending_orders") or [])
        if isinstance(po, dict) and str(po.get("side") or "").upper() == "BUY"
    )
    return round(max(total, float(st.get("frozen_cash") or 0.0)), 2)

def _find_cond(st: dict[str, Any], cid: str) -> dict[str, Any] | None:
    return next((co for co in (st.get("cond_orders") or []) if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == cid), None)

def has_duplicate_active_order(state: dict[str, Any], ts_code: str, side: str, order_type: str, price: float | None) -> bool:
    """检查 pending_orders 中是否已有同 (ts_code, side, order_type, round_price(price)) 的 REPORTED/PARTIAL 挂单。"""
    norm_c, side_u, otype_l = normalize_ts_code(ts_code), str(side or "").upper(), str(order_type or "limit").lower()
    if otype_l != "limit" or price is None:
        return False
    try:
        px_f = float(price)
    except (TypeError, ValueError):
        return False
    if px_f <= 0:
        return False
    target_px = round_price(px_f, norm_c)
    return any(
        isinstance(po, dict)
        and str(po.get("status") or "REPORTED").upper() in ("REPORTED", "PARTIAL")
        and normalize_ts_code(str(po.get("ts_code") or "")) == norm_c
        and str(po.get("side") or "").upper() == side_u
        and str(po.get("order_type") or "limit").lower() == otype_l
        and (po_px := float(po.get("price") or po.get("limit_price") or 0.0)) > 0
        and abs(round_price(po_px, norm_c) - target_px) <= 1e-9
        for po in (state.get("pending_orders") or [])
    )

def collect_live_wanted_codes(store: SimStore) -> list[str]:
    """汇总所有未归档 live_paper 宇宙的持仓/挂单/活跃条件单代码（去重排序）。"""
    codes: set[str] = set()
    try:
        for _, st in _iter_live_universes(store):
            codes |= _extract_state_codes(st, include_positions=True, normalize=True)
    except Exception:  # noqa: BLE001
        return []
    return sorted(codes)

def dispatch_live_quotes(ctx: Any, store: SimStore, md: SimMarketData, batch: dict[str, dict[str, Any]]) -> None:
    """将实时行情 batch 派发至所有存在挂单或活跃条件单的未归档 live_paper 宇宙。"""
    if not isinstance(batch, dict) or not batch:
        return
    try:
        takeover = is_live_paper_takeover_enabled()
        for uid, st in _iter_live_universes(store):
            if takeover and uid == DEFAULT_LIVE_UID:
                continue
            try:
                if st.get("pending_orders") or any(
                    isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE"
                    for co in (st.get("cond_orders") or [])
                ):
                    SimPaperServiceAdapter(store, md, ctx, uid=uid, is_replay_mode=False).on_quotes(batch)
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass

class SimPaperOrderError(HTTPException):
    """兼容 paper/backend.py 的业务异常（FastAPI 路由层直接按 status_code 返回 JSON 错误）。"""

    def __init__(self, message: str, code: str = "invalid", status: int = 422) -> None:
        self.code, self.status = code, status
        super().__init__(status_code=status, detail=f"{message}（{code}）" if code else message)

def _state_to_paper_account_dict(state: dict[str, Any], trade_date: str | None = None) -> dict[str, Any]:
    """将 sim 宇宙 state 转为 paper/views.py 识别的 account 字典。"""
    d8 = norm_date8(trade_date or state.get("trade_date")) or today8()
    positions_out: dict[str, dict[str, Any]] = {}
    for code, pos in (state.get("positions") or {}).items():
        if not isinstance(pos, dict) or int(pos.get("qty") or 0) <= 0:
            continue
        qty, frozen = int(pos["qty"]), max(0, int(pos.get("frozen_qty") or 0))
        avail_nf = compute_available_qty({**pos, "frozen_qty": 0}, d8, code, state=state)
        lots = pos.get("lots") or []
        opened = str(lots[0].get("buy_date") or d8) if lots and isinstance(lots[0], dict) else d8
        avg_cost = round(float(pos.get("avg_cost") or 0.0), 4)
        positions_out[code] = {
            "ts_code": code, "name": str(pos.get("name") or ""), "qty": qty,
            "available_qty": max(0, avail_nf - frozen), "frozen_qty": frozen,
            "today_bought": 0 if is_etf(code) else max(0, qty - avail_nf),
            "cost_price": avg_cost, "avg_cost": avg_cost,
            "last_price": round(float(pos.get("last_price") or avg_cost), 4),
            "opened_at": date8_to_iso(opened) or opened,
        }
    return {
        "initial_cash": round(float(state.get("initial_cash") or DEFAULT_INITIAL_CASH), 2),
        "cash": round(float(state.get("cash") or 0.0), 2),
        "realized_pnl": round(float(state.get("realized_pnl") or 0.0), 2),
        "positions": positions_out, "updated_at": str(state.get("updated_at") or now_str()),
        "trade_date": date8_to_iso(d8) or d8, "source": f"sim:{state.get('uid')}",
    }

def sync_paper_account_mirror(store: SimStore, state: dict[str, Any]) -> Path:
    """在 sim 自身宇宙目录同步 paper_account.json 镜像。"""
    mirror_path = store.universe_dir(str(state["uid"])) / "paper_account.json"
    atomic_write_json_file(mirror_path, _state_to_paper_account_dict(state), indent=2)
    return mirror_path

def _ensure_mirror(store: SimStore, state: dict[str, Any]) -> None:
    if not (store.universe_dir(str(state["uid"])) / "paper_account.json").is_file():
        sync_paper_account_mirror(store, state)

def ensure_live_universe(store: SimStore) -> dict[str, Any]:
    """确保存在至少一个活跃实时模拟盘宇宙（默认 uid=live_default）。"""
    if (active := store.get_active_universe("live")) is not None:
        _ensure_mirror(store, active)
        return active
    if (existing := store.get_universe(DEFAULT_LIVE_UID)) is not None and not existing.get("archived"):
        store.set_active_universe("live", DEFAULT_LIVE_UID)
        sync_paper_account_mirror(store, existing)
        return existing
    created = store.create_universe(
        name="主模拟盘", mode="live_paper", uid=DEFAULT_LIVE_UID, initial_cash=DEFAULT_INITIAL_CASH,
        trade_date=today8(), sim_time=now_str()[11:19], set_active=True,
    )
    sync_paper_account_mirror(store, created)
    return created

def _exec_to_paper_trade(ex: dict[str, Any]) -> dict[str, Any]:
    d8, ts_raw = norm_date8(ex.get("trade_date")) or today8(), str(ex.get("ts") or "")
    iso, hms = date8_to_iso(d8), (ts_raw[11:19] if len(ts_raw) >= 19 else "10:00:00")
    created = f"{iso} {hms}" if iso else (ts_raw or now_str())
    oid, code = str(ex.get("order_id") or ex.get("exec_id") or ""), str(ex.get("ts_code") or "")
    px, qty, side = round(float(ex.get("price") or 0.0), 4), int(ex.get("qty") or 0), str(ex.get("side") or "").upper()
    return {
        "paper_order_id": oid, "order_id": oid, "ts_code": code, "code": code, "name": str(ex.get("name") or ""),
        "side": side, "order_type": "limit", "limit_price": px, "qty": qty, "filled_qty": qty, "filled_price": px,
        "filled_amount": round(float(ex.get("amount") or (px * qty)), 2),
        "fee": round(float(ex.get("fee") or 0.0), 2), "status": "FILLED", "kind": side, "source": "manual",
        "created_at": created, "closed_at": created, "matched_bar": created, "note": str(ex.get("reason") or ex.get("tag") or ""),
    }

def _pending_to_paper_order(po: dict[str, Any]) -> dict[str, Any]:
    d8, ts_raw = norm_date8(po.get("trade_date")) or today8(), str(po.get("created_at") or "")
    oid, code = str(po.get("order_id") or ""), str(po.get("ts_code") or "")
    return {
        "paper_order_id": oid, "order_id": oid, "ts_code": code, "code": code, "name": str(po.get("name") or ""),
        "side": str(po.get("side") or "").upper(), "order_type": str(po.get("order_type") or "limit"),
        "limit_price": float(po.get("price") or 0.0), "qty": int(po.get("qty") or 0),
        "filled_qty": int(po.get("filled_qty") or 0), "filled_price": float(po.get("filled_price") or 0.0),
        "fee": 0.0, "status": str(po.get("status") or "REPORTED"), "source": str(po.get("source") or "manual"),
        "created_at": ts_raw if len(ts_raw) >= 19 else f"{date8_to_iso(d8)} 09:30:00", "note": str(po.get("note") or ""),
    }

def _cond_to_paper_cond(co: dict[str, Any], cur_d8: str, avail_map: dict[str, int]) -> dict[str, Any]:
    code, ctype = normalize_ts_code(str(co.get("ts_code") or co.get("code") or "")), str(co.get("type") or "stop_loss")
    default_side, default_label = _COND_LABELS.get(ctype, ("SELL", ctype))
    side = str(co.get("side") or default_side or "SELL").upper()
    vu, days_left = norm_date8(co.get("valid_until")), None
    if vu and cur_d8:
        try:
            days_left = (_dt.datetime.strptime(vu, "%Y%m%d").date() - _dt.datetime.strptime(cur_d8, "%Y%m%d").date()).days
        except ValueError:
            pass
    return {
        "cond_id": str(co.get("cond_id") or co.get("id") or ""), "code": code, "ts_code": code,
        "name": str(co.get("name") or ""), "type": ctype, "label": str(co.get("label") or default_label),
        "side": side, "qty": int(co.get("qty") or 0), "order_type": str(co.get("order_type") or "market"),
        "limit_price": co.get("limit_price"), "status": str(co.get("status") or "ACTIVE"),
        "trigger": {
            "price": co.get("trigger_price"),
            "pct": co.get("trail_pct") if co.get("trail_pct") is not None else co.get("pct"),
            "amount": co.get("amount"), "at": co.get("at"),
        },
        "trigger_price": co.get("trigger_price"), "trail_pct": co.get("trail_pct"),
        "created_at": str(co.get("created_at") or now_str()), "closed_at": co.get("closed_at") or co.get("triggered_at"),
        "valid_until": vu or None, "days_left": days_left, "long_term": bool(co.get("long_term", False)),
        "expiring": bool(days_left is not None and days_left <= 3),
        "t1_locked": bool(side == "SELL" and avail_map.get(code, 0) <= 0), "note": str(co.get("note") or ""),
    }

def _make_pending_rec(
    order_id: str, ts: str, name: str, side: str, qty: int, price: float, otype: str,
    d8: str, ts_str: str, source: str, note: str, *, status: str = "REPORTED",
    filled_qty: int = 0, filled_price: float | None = None,
) -> dict[str, Any]:
    return {
        "order_id": order_id, "ts_code": ts, "name": name, "side": side, "qty": qty,
        "filled_qty": filled_qty, "price": round_price(price, ts), "order_type": otype,
        "trade_date": d8, "created_at": ts_str, "status": status, "tif": "DAY",
        "source": source, "note": str(note or ""),
        **({"filled_price": filled_price} if filled_price is not None else {}),
    }

class _SimBrokerShim:
    """兼容 paper/backend.py 中 svc.broker.load_trades() 与 svc.broker.load_account()。"""

    def __init__(self, adapter: "SimPaperServiceAdapter") -> None:
        self._adapter = adapter

    def load_trades(self) -> list[dict[str, Any]]:
        st = self._adapter._state()
        out = [_exec_to_paper_trade(e) for e in self._adapter.store.load_executions(self._adapter.uid)]
        out.extend(_pending_to_paper_order(po) for po in (st.get("pending_orders") or []) if isinstance(po, dict))
        return out

    def load_account(self) -> dict[str, Any]:
        return self._adapter.account()

class SimPaperServiceAdapter:
    """兼容 PaperOrderService 全公开方法的 sim 多宇宙适配器。"""

    def __init__(self, store: SimStore, md: SimMarketData, ctx: Any, *, uid: str, is_replay_mode: bool = False) -> None:
        self.store, self.md, self.ctx, self.uid = store, md, ctx, uid
        self.is_replay_mode, self.state_dir, self.signal_provider = bool(is_replay_mode), str(store.universe_dir(uid)), None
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
            d8, hms = self._cur_date_time(state if isinstance(state, dict) else self._state())
            return is_trading_session(hms, d8)
        return live_session_status(self.ctx)

    def _state(self) -> dict[str, Any]:
        if (st := self.store.get_universe(self.uid)) is not None:
            return st
        if self.uid == DEFAULT_LIVE_UID:
            return ensure_live_universe(self.store)
        raise SimPaperOrderError(f"模拟宇宙不存在：{self.uid}", "invalid", 404)

    def _cur_date_time(self, state: dict[str, Any]) -> tuple[str, str]:
        if self.is_replay_mode:
            sim_ctx = get_sim_context()
            d8 = norm_date8(sim_ctx.as_of_date) or norm_date8(state.get("trade_date")) or today8()
            return d8, str(sim_ctx.as_of_time or state.get("sim_time") or "15:00:00")
        cur = _matching.now_beijing()
        return cur.strftime("%Y%m%d"), cur.strftime("%H:%M:%S")

    def _prepare_state(self, *, sync_fast: bool = False, roll_live: bool = True) -> tuple[dict[str, Any], str, str]:
        if sync_fast and self.is_replay_mode:
            _replay.sync_fast_state_to_disk(self.store, self.uid)
        st = self._state()
        d8, hms = self._cur_date_time(st)
        if roll_live and not self.is_replay_mode and ensure_live_date_rolled(st, d8, hms) is not None:
            st = self.store.save_universe(st)
            sync_paper_account_mirror(self.store, st)
        return st, d8, hms

    def _read_state_rolled(self) -> tuple[dict[str, Any], str]:
        if not self.is_replay_mode:
            with universe_lock(self.uid):
                st, d8, _ = self._prepare_state(sync_fast=False, roll_live=True)
                return st, d8
        st = self._state()
        return st, self._cur_date_time(st)[0]

    def _commit_state(self, st: dict[str, Any], *, mirror: bool = True, feed_code: str = "") -> dict[str, Any]:
        st = self.store.save_universe(st)
        if self.is_replay_mode:
            _replay.invalidate_fast_state(self.uid)
        elif feed_code:
            _ensure_feed_codes(self.ctx, [feed_code])
        if mirror:
            sync_paper_account_mirror(self.store, st)
        return st

    def _build_account_view(self, st: dict[str, Any], d8: str) -> dict[str, Any]:
        acct = _state_to_paper_account_dict(st, trade_date=d8)
        cash, frozen = float(acct.get("cash") or 0.0), _calc_frozen_cash(st)
        mv = sum(int(p.get("qty") or 0) * float(p.get("cost_price") or 0.0) for p in (acct.get("positions") or {}).values() if isinstance(p, dict))
        return {
            "available_cash": round(max(0.0, cash - frozen), 2), "total_asset": round(cash + mv, 2),
            "frozen_cash": frozen, "positions": acct.get("positions") or {}, "updated_at": acct.get("updated_at") or now_str(),
        }

    # ------------------------------------------------------------ 通用状态读口
    def trade_mode(self) -> str:
        return "paper"

    def live_order_enabled(self) -> bool:
        return False

    def account(self) -> dict[str, Any]:
        st, d8 = self._read_state_rolled()
        return _state_to_paper_account_dict(st, trade_date=d8)

    def cash(self) -> float:
        return round(float(self._state().get("cash") or 0.0), 2)

    def frozen_cash(self) -> float:
        return _calc_frozen_cash(self._state())

    def available_cash(self) -> float:
        st = self._state()
        return round(max(0.0, round(float(st.get("cash") or 0.0), 2) - _calc_frozen_cash(st)), 2)

    def position(self, code: str) -> dict[str, Any]:
        return (self.account().get("positions") or {}).get(normalize_ts_code(code)) or {}

    def frozen_qty(self, code: str) -> int:
        ts, st = normalize_ts_code(code), self._state()
        pos = (st.get("positions") or {}).get(ts)
        f_pos = int(pos.get("frozen_qty") or 0) if isinstance(pos, dict) else 0
        f_po = sum(
            max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))
            for po in (st.get("pending_orders") or [])
            if isinstance(po, dict) and str(po.get("side") or "").upper() == "SELL" and normalize_ts_code(str(po.get("ts_code") or "")) == ts
        )
        return max(f_pos, f_po)

    def bought_today(self, code: str) -> int:
        ts, d8 = normalize_ts_code(code), self._cur_date_time(self._state())[0]
        return sum(
            int(ex.get("qty") or 0) for ex in self.store.load_executions(self.uid, ts_code=ts)
            if str(ex.get("side") or "").upper() == "BUY" and norm_date8(ex.get("trade_date")) == d8
        )

    def available_qty(self, code: str) -> int:
        ts, st = normalize_ts_code(code), self._state()
        return compute_available_qty((st.get("positions") or {}).get(ts), self._cur_date_time(st)[0], ts, state=st)

    def account_view(self) -> dict[str, Any]:
        st, d8 = self._read_state_rolled()
        return self._build_account_view(st, d8)

    def list_orders(self, day: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        target_d8 = norm_date8(day) or self._read_state_rolled()[1]
        rows = [r for r in self.broker.load_trades() if norm_date8(str(r.get("created_at") or "")[:10]) == target_d8]
        rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        return rows[: max(1, int(limit))]

    def list_conditions(self, code: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        st = self._state()
        d8 = self._cur_date_time(st)[0]
        want_c, want_s = (normalize_ts_code(code) if code else ""), (str(status).upper() if status else "")
        avail_map = {c: compute_available_qty(p, d8, c) for c, p in (st.get("positions") or {}).items() if isinstance(p, dict)}
        out = [
            item for co in (st.get("cond_orders") or []) if isinstance(co, dict)
            for item in (_cond_to_paper_cond(co, d8, avail_map),)
            if (not want_c or item["code"] == want_c) and (not want_s or str(item["status"]).upper() == want_s)
        ]
        out.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
        return out

    # ------------------------------------------------------------ 行情三件套
    def quote_for(self, ts_code: str) -> dict[str, Any]:
        if not (ts := normalize_ts_code(ts_code)):
            return {}
        if self.is_replay_mode:
            d8, hms = self._cur_date_time(self._state())
            pack = self.md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=15, adjust="raw")
            if (last := pack.get("last_price")) is None or float(last) <= 0:
                return {}
            pre, tbar, px = pack.get("prev_close"), pack.get("today_bar") or {}, float(last)
            return {
                "code": ts, "last": px, "price": px, "pre_close": pre, "prev_close": pre,
                "high": tbar.get("high") or px, "low": tbar.get("low") or px,
                "limit_up": pack.get("limit_up"), "limit_down": pack.get("limit_down"),
                "quote_time": hms, "fresh": True, "src": "sim:replay",
            }
        if hasattr(qmod := getattr(self.ctx, "quotes", None), "order_quote"):
            try:
                if isinstance(q := qmod.order_quote(ts), dict) and q.get("last"):
                    return q
            except Exception:  # noqa: BLE001
                pass
        return {}

    def quote_map(self, codes: Iterable[str]) -> dict[str, dict[str, Any]]:
        codes = [codes] if isinstance(codes, str) else (codes or ())
        return {k: q for c in codes if (k := str(c or "").strip()) and isinstance(q := self.quote_for(k), dict) and q}

    def valuation_quote_map(self, codes: Iterable[str]) -> dict[str, dict[str, Any]]:
        return self.quote_map(codes)

    # ------------------------------------------------------------ 下单 / 撤单 / 条件单
    def _sync_frozen_fields(self, st: dict[str, Any]) -> None:
        sync_frozen_fields(st)

    def place(
        self, code: str, side: str, qty: int, price: float | None = None, order_type: str = "limit",
        quote: dict[str, Any] | None = None, source: str = "manual", name: str = "", note: str = "",
        meta: dict[str, Any] | None = None, allow_off_hours: bool = False, allow_duplicate: bool = False,
    ) -> dict[str, Any]:
        ts, side_u, otype = normalize_ts_code(code), str(side or "").upper(), str(order_type or "limit").lower()
        for bad, msg in (
            (not ts or "." not in ts, f"非法证券代码：{code!r}"),
            (side_u not in ("BUY", "SELL"), f"非法方向：{side!r}"),
            (otype not in ("limit", "market"), f"非法委托方式：{order_type!r}"),
        ):
            if bad:
                raise SimPaperOrderError(msg, "invalid", 422)
        try:
            qty_i = int(qty)
        except (TypeError, ValueError):
            raise SimPaperOrderError(f"非法数量：{qty!r}", "invalid", 422) from None
        m_dict = meta or {}
        allow_dup = bool(allow_duplicate) or bool(m_dict.get("allow_duplicate", False))
        with universe_lock(self.uid):
            st, d8, hms = self._prepare_state(sync_fast=True, roll_live=True)
            if not allow_dup and has_duplicate_active_order(st, ts, side_u, otype, price):
                raise SimPaperOrderError(f"已存在相同标的({ts})、方向({side_u})与委托价({price})的活跃挂单，防止重复下单", "duplicate_active_order", 409)
            in_sess, sess_msg = (True, "allow_off_hours") if allow_off_hours else self._session_status(st)
            nm, order_id, ts_str = str(name or self.md.get_stock_name(ts) or ts), f"sim_{d8}_{uuid.uuid4().hex[:8]}", f"{date8_to_iso(d8)} {hms}"
            order_req: dict[str, Any] = {
                "order_id": order_id, "ts_code": ts, "name": nm, "side": side_u, "qty": qty_i,
                "order_type": otype, "price": price, "trade_date": d8, "ts": ts_str,
                "tag": str(m_dict.get("logic_tag") or ""), "logic_tag": str(m_dict.get("logic_tag") or ""),
                "mood_tag": str(m_dict.get("mood_tag") or ""), "stop_loss_1r": m_dict.get("stop_loss_1r"),
            }
            q5 = bar_in = prev_close = None
            if self.is_replay_mode:
                pack = self.md.get_bars_with_intraday_synthesis(ts, d8, hms, limit=5, adjust="raw", session_id=self.uid)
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
                st, order_req, quote5=q5, bar=bar_in, prev_close=prev_close, as_of_time=hms, as_of_date=d8,
                enforce_session=True, session_ok=in_sess, session_reason=sess_msg, allow_off_hours=allow_off_hours,
            )
            status = str(match_res.get("status") or "REJECTED")
            if status == "REJECTED":
                code_err = "closed" if (c0 := str(match_res.get("code") or "rejected").lower()) == "off_hours_market_rejected" else c0
                raise SimPaperOrderError(str(match_res.get("reason") or "委托被拒"), code_err, 422 if code_err in _REJECT_422_CODES else 409)
            warnings: list[str] = []
            if execution is not None:
                self.store.append_execution(self.uid, execution)
                self.store.append_decision(self.uid, {
                    "order_id": order_id, "trade_date": d8, "ts": ts_str, "action": side_u, "ts_code": ts,
                    "logic_tag": order_req["logic_tag"], "mood_tag": order_req["mood_tag"],
                    "stop_loss_1r": order_req["stop_loss_1r"], "note": str(note or ""),
                })
                order_out = _exec_to_paper_trade(execution)
                order_out["order_type"] = otype
                if otype == "limit" and price is not None:
                    order_out["limit_price"] = round_price(float(price), ts)
                rem_qty = int(match_res.get("remaining_qty") or 0)
                if status == "PARTIAL" and otype == "limit" and rem_qty > 0:
                    st.setdefault("pending_orders", []).append(_make_pending_rec(
                        order_id, ts, nm, side_u, qty_i, float(price or execution["price"]), otype, d8, ts_str, source, note,
                        status="PARTIAL", filled_qty=int(execution["qty"]), filled_price=float(execution["price"]),
                    ))
                    self._sync_frozen_fields(st)
                    order_out.update({"status": "PARTIAL", "qty": qty_i, "filled_qty": int(execution["qty"])})
                    warnings.append(f"部分成交 {execution['qty']}/{qty_i} 股，剩余 {rem_qty} 股已挂单排队")
                elif status == "PARTIAL":
                    warnings.append(f"部分成交 {execution['qty']} 股（单 Bar 流动性占比上限）")
            else:
                fb_px = float((q5 or {}).get("last") or (bar_in or {}).get("close") or prev_close or 0.0)
                po = _make_pending_rec(order_id, ts, nm, side_u, qty_i, float(price if price is not None else fb_px), otype, d8, ts_str, source, note)
                st.setdefault("pending_orders", []).append(po)
                self._sync_frozen_fields(st)
                order_out = _pending_to_paper_order(po)
                warnings.append(f"已挂单：{match_res.get('reason') or '等待价格触及成交'}")
            st = self._commit_state(st, mirror=True, feed_code=ts)
            return {"order": order_out, "warnings": warnings, "account": self._build_account_view(st, d8)}

    @staticmethod
    def _normalize_quote5(q: dict[str, Any]) -> dict[str, Any]:
        last = float(q.get("last") or q.get("price") or 0.0)
        out: dict[str, Any] = {
            "last": last, "prev_close": q.get("pre_close") or q.get("prev_close"),
            **{k: q[k] for k in ("open", "limit_up", "limit_down", "vol_unit") if q.get(k) is not None},
            **({"fresh": q["fresh"]} if "fresh" in q else {}),
        }
        for list_k, pref, short in (("asks", "ask", "a"), ("bids", "bid", "b")):
            if list_k in q and isinstance(q.get(list_k), list):
                norm_lv: list[dict[str, Any]] = []
                for lv in (q.get(list_k) or [])[:5]:
                    if not isinstance(lv, dict) or (px := float(lv["price"] if "price" in lv else (lv.get("p") or 0.0))) <= 0:
                        continue
                    vk = "vol_shares" if "vol_shares" in lv else next((k for k in ("vol", "volume", "v") if k in lv), None)
                    if vk is None:
                        norm_lv.append({"price": px})
                    elif (vv := lv.get(vk)) is None or float(vv) > 0:
                        norm_lv.append({"price": px, ("vol_shares" if vk == "vol_shares" else "vol"): vv})
                out[list_k] = norm_lv
                if norm_lv:
                    out[f"{pref}1_p"] = norm_lv[0]["price"]
                    if norm_lv[0].get("vol") is not None:
                        out[f"{pref}1_v"] = norm_lv[0]["vol"]
                else:
                    out[f"{pref}1_p"] = out[f"{pref}1_v"] = 0.0
            else:
                for idx in range(1, 6):
                    for k in (f"{pref}{idx}_p", f"{pref}{idx}", f"{short}{idx}_p", f"{pref}{idx}_v", f"{pref}{idx}_vol", f"{short}{idx}_v", f"{pref}{idx}_shares"):
                        if k in q:
                            out[k] = q[k]
                if not any(k in out for k in (f"{pref}1_p", f"{pref}1", f"{short}1_p")):
                    out[f"{pref}1_p"] = last
        return out

    def cancel_order(self, order_id: str) -> dict[str, Any]:
        if not (oid := str(order_id or "").strip()):
            raise SimPaperOrderError("缺少委托号", "invalid", 422)
        with universe_lock(self.uid):
            st, d8, hms = self._prepare_state(sync_fast=True, roll_live=False)
            pend = list(st.get("pending_orders") or [])
            idx = next((i for i, o in enumerate(pend) if isinstance(o, dict) and str(o.get("order_id") or "") == oid), None)
            if idx is None:
                if any(str(e.get("order_id") or "") == oid for e in self.store.load_executions(self.uid)):
                    raise SimPaperOrderError("该委托已成交，不能撤", "invalid", 409)
                raise SimPaperOrderError(f"委托不存在：{oid}", "invalid", 404)
            if str(st.get("mode") or "live_paper") in ("live_paper", "tm_campaign"):
                t_code = str(pend[idx].get("ts_code") or "")
                ok_c, reason_c = can_cancel_order(hms, d8, ts_code=t_code) if self.is_replay_mode else live_can_cancel_status(self.ctx, ts_code=t_code)
                if not ok_c:
                    raise SimPaperOrderError(reason_c or "集合竞价不可撤期（09:20–09:25 / 14:57–15:00），禁止撤单", "cancel_locked", 409)
            removed = pend.pop(idx)
            st["pending_orders"] = pend
            self._sync_frozen_fields(st)
            st = self._commit_state(st, mirror=True)
            self.store.append_decision(self.uid, {"order_id": oid, "trade_date": str(st.get("trade_date") or today8()), "action": "CANCEL", "ts_code": str(removed.get("ts_code") or ""), "note": "撤单"})
            return {"order_id": oid, "status": "CANCELLED"}

    def add_condition(
        self, code: str, ctype: str, qty: int, trigger_price: float | None = None, pct: float | None = None,
        amount: float | None = None, order_type: str = "market", limit_price: float | None = None,
        side: str | None = None, at: str | None = None, valid_until: str | None = None, group: str | None = None,
        confirm_count: int = 1, buffer_atr: float | None = None, signal: str | None = None, target: str | None = None,
        tol: float | None = None, quote: dict[str, Any] | None = None, name: str = "", note: str = "",
    ) -> dict[str, Any]:
        if not (ts := normalize_ts_code(code)):
            raise SimPaperOrderError(f"非法证券代码：{code!r}", "invalid", 422)
        if int(qty or 0) <= 0:
            raise SimPaperOrderError("条件单数量必须大于 0", "invalid", 422)
        default_side, default_label = _COND_LABELS.get(str(ctype or ""), ("SELL", str(ctype or "")))
        with universe_lock(self.uid):
            st, d8, hms = self._prepare_state(sync_fast=True, roll_live=False)
            cid = f"cond_{d8}_{uuid.uuid4().hex[:8]}"
            rec = {
                "cond_id": cid, "id": cid, "ts_code": ts, "code": ts, "name": str(name or self.md.get_stock_name(ts) or ts),
                "type": str(ctype), "label": default_label, "side": str(side or default_side or "SELL").upper(), "qty": int(qty),
                "trigger_price": float(trigger_price) if trigger_price is not None else None,
                "trail_pct": float(pct) if pct is not None else None, "pct": float(pct) if pct is not None else None,
                "amount": float(amount) if amount is not None else None, "order_type": str(order_type or "market"),
                "limit_price": float(limit_price) if limit_price is not None else None,
                "at": at, "valid_until": norm_date8(valid_until) if valid_until else None,
                "status": "ACTIVE", "created_at": f"{date8_to_iso(d8)} {hms}", "note": str(note or ""),
            }
            st.setdefault("cond_orders", []).append(rec)
            st = self._commit_state(st, mirror=False, feed_code=ts)
            return _cond_to_paper_cond(rec, d8, {ts: compute_available_qty((st.get("positions") or {}).get(ts), d8, ts, state=st)})

    def cancel_condition(self, cond_id: str) -> dict[str, Any]:
        cid = str(cond_id or "").strip()
        with universe_lock(self.uid):
            st, d8, hms = self._prepare_state(sync_fast=True, roll_live=False)
            if (target := _find_cond(st, cid)) is None:
                raise SimPaperOrderError(f"条件单不存在：{cid}", "invalid", 404)
            if str(target.get("status") or "").upper() != "ACTIVE":
                raise SimPaperOrderError(f"条件单已是终态（{target.get('status')}）", "invalid", 409)
            target["status"], target["closed_at"] = "CANCELLED", f"{date8_to_iso(d8)} {hms}"
            self._commit_state(st, mirror=False)
            return _cond_to_paper_cond(target, d8, {})

    def evaluate(self, quotes: dict[str, dict[str, Any]], force: bool = False) -> dict[str, Any]:
        with universe_lock(self.uid):
            st, d8, hms = self._prepare_state(sync_fast=True, roll_live=True)
            if not force and not self._session_status(st)[0]:
                return {"triggered": [], "cancelled": [], "expired": [], "skipped": "closed"}
            active = [co for co in (st.get("cond_orders") or []) if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE"]
            if not active or not isinstance(quotes, dict):
                return {"triggered": [], "cancelled": [], "expired": []}
            triggered = evaluate_cond_orders(active, quotes, state=st)
            expired_ids = [str(co.get("cond_id") or co.get("id") or "") for co in active if str(co.get("status") or "").upper() == "EXPIRED"]
            if expired_ids:
                st = self._commit_state(st, mirror=False)
            done_list: list[dict[str, Any]] = []
            for item in triggered:
                code, q = item["ts_code"], quotes.get(item["ts_code"]) or {}
                if item.get("t1_blocked") or (not force and isinstance(q, dict) and q.get("fresh") is False):
                    continue
                c_otype = ot if (ot := str(item.get("order_type") or "market").strip().lower()) in ("limit", "market") else "market"
                c_lp = item.get("limit_price")
                c_lp = item.get("trigger_price") if (c_otype == "limit" and (c_lp is None or float(c_lp) <= 0)) else c_lp
                try:
                    res = self.place(
                        code, item["side"], int(item.get("qty") or 0),
                        price=float(c_lp) if (c_otype == "limit" and c_lp is not None) else None,
                        order_type=c_otype, quote=q, source="conditional", note=item.get("detail") or "", allow_off_hours=force,
                    )
                    st2 = self._state()
                    if (co := _find_cond(st2, item["cond_id"])) is not None:
                        co["status"], co["closed_at"] = "TRIGGERED", f"{date8_to_iso(d8)} {hms}"
                    self._commit_state(st2, mirror=False)
                    done_list.append({"cond_id": item["cond_id"], "code": code, "order": res.get("order")})
                except Exception:  # noqa: BLE001
                    continue
            return {"triggered": done_list, "cancelled": [], "expired": expired_ids}

    def match_pending(self, quotes: dict[str, dict[str, Any]], only_sources: tuple[str, ...] = ("manual", "conditional")) -> list[dict[str, Any]]:
        with universe_lock(self.uid):
            st, d8, hms = self._prepare_state(sync_fast=True, roll_live=True)
            in_sess, sess_msg = self._session_status(st)
            if not in_sess:
                return []
            ts_str, pend_all = f"{date8_to_iso(d8)} {hms}", [po for po in (st.get("pending_orders") or []) if isinstance(po, dict)]
            filled, keep, changed = [], [], False
            for idx, po in enumerate(pend_all):
                if only_sources and str(po.get("source") or "manual") not in only_sources:
                    keep.append(po)
                    continue
                if (rem_qty := max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))) <= 0:
                    changed = True
                    continue
                code = normalize_ts_code(str(po.get("ts_code") or ""))
                q = (quotes or {}).get(code)
                if not isinstance(q, dict) or not q.get("last") or q.get("fresh") is False:
                    keep.append(po)
                    continue
                q5 = self._normalize_quote5(q)
                st["pending_orders"] = keep + pend_all[idx + 1:]
                self._sync_frozen_fields(st)
                ex, _ = execute_order(
                    st, {**po, "qty": rem_qty, "trade_date": d8, "ts": ts_str, "_pending_recheck": True},
                    quote5=q5, prev_close=q5.get("prev_close"), as_of_time=hms, as_of_date=d8,
                    enforce_session=True, session_ok=in_sess, session_reason=sess_msg,
                )
                if ex is not None:
                    self.store.append_execution(self.uid, ex)
                    filled.append({"order_id": po.get("order_id"), "code": code, "filled_price": ex["price"], "qty": ex["qty"]})
                    changed = True
                    prev_fq, prev_fp = int(po.get("filled_qty") or 0), float(po.get("filled_price") or 0.0)
                    if (new_filled := prev_fq + int(ex["qty"])) < int(po.get("qty") or 0):
                        vwap_fp = round_price((prev_fq * prev_fp + int(ex["qty"]) * float(ex["price"])) / new_filled, code)
                        keep.append({**po, "filled_qty": new_filled, "filled_price": vwap_fp, "status": "PARTIAL"})
                else:
                    keep.append(po)
            st["pending_orders"] = keep
            self._sync_frozen_fields(st)
            if changed:
                self._commit_state(st, mirror=True)
            return filled

    def maybe_drive_pending(self, throttle_s: float = 2.0) -> dict[str, Any]:
        """便携版无后台推送时轮询兜底：节流拉取挂单/条件单标的实时行情并驱动 on_quotes。"""
        if self.is_replay_mode:
            return {"driven": False, "reason": "replay"}
        now_m = time.monotonic()
        with _DRIVE_LOCK:
            if throttle_s > 0 and (now_m - _LAST_DRIVE_TS.get(self.uid, 0.0)) < float(throttle_s):
                return {"driven": False, "reason": "throttled"}
            _LAST_DRIVE_TS[self.uid] = now_m
        try:
            if not (codes := sorted(_extract_state_codes(self._state(), include_positions=False, normalize=True))):
                return {"driven": False, "reason": "idle"}
            if q_map := self.quote_map(codes):
                self.on_quotes(q_map)
            return {"driven": True, "codes": codes}
        except Exception:  # noqa: BLE001
            return {"driven": False, "reason": "error"}

    def wanted_codes(self) -> list[str]:
        return sorted(_extract_state_codes(self._state(), include_positions=True, normalize=False))

    def on_quotes(self, quotes: dict[str, dict[str, Any]]) -> None:
        if not self.is_replay_mode and isinstance(quotes, dict) and quotes:
            try:
                self.evaluate(quotes)
                self.match_pending(quotes)
            except Exception:  # noqa: BLE001
                pass

# ------------------------------------------------------------ paper.service 钩子注册与旧流水导入

def is_live_paper_takeover_enabled() -> bool:
    """实盘态是否由 sim 接管 ctx.paper：默认关闭（"0"），仅显式设为 "1" 且未设 PANEL_V2_PAPER_DIR 时开启。"""
    return (not os.environ.get("PANEL_V2_PAPER_DIR", "").strip()) and os.environ.get("PANEL_V2_SIM_TAKEOVER_PAPER", "0").strip() == "1"

def register_paper_bridge(
    ctx: Any, store: SimStore, md: SimMarketData, *, fallback_hook: Callable[[], Any] | None = None,
) -> Callable[[], Any]:
    """注册 paper.service 钩子：回放态路由战役宇宙；实盘态默认回退旧 paper，显式开启方接管 live_paper。"""
    prev_hook = fallback_hook if callable(fallback_hook) else get_hook("paper.service")
    if getattr(prev_hook, "_is_sim_paper_router", False):
        prev_hook = getattr(prev_hook, "_prev_hook", None)

    def _mk(st: dict[str, Any], replay_mode: bool) -> SimPaperServiceAdapter:
        _ensure_mirror(store, st)
        return SimPaperServiceAdapter(store, md, ctx, uid=str(st["uid"]), is_replay_mode=replay_mode)

    def _router() -> Any:
        sim_ctx = get_sim_context()
        if is_replay():
            sid = sim_ctx.session_id
            st = store.get_universe(sid) if sid not in (None, "", "active", "adhoc") else None
            st = st if (st is not None and st.get("mode") == "tm_campaign") else store.get_active_universe("replay")
            if st is not None:
                return _mk(st, True)
        req_uid = str(getattr(sim_ctx, "session_id", None) or "").strip()
        if req_uid and req_uid.lower() not in ("paper", "default", "legacy", "active", "adhoc"):
            if (exp_st := store.get_universe(req_uid)) is not None and not exp_st.get("archived"):
                return _mk(exp_st, False)
        if not is_live_paper_takeover_enabled() and callable(prev_hook):
            return prev_hook()
        return _mk(ensure_live_universe(store), False)
    _router._is_sim_paper_router, _router._prev_hook = True, prev_hook  # type: ignore[attr-defined]
    if callable(reg := getattr(ctx, "register_hook", None)):
        reg("paper.service", _router)
        reg("sim.live_wanted_codes", lambda: collect_live_wanted_codes(store))
    else:
        _register_contract_hook("sim.live_wanted_codes", lambda: collect_live_wanted_codes(store))
    try:
        if (feed := getattr(ctx, "feed", None)) is not None:
            if callable(getattr(feed, "add_listener", None)):
                feed.add_listener(lambda batch: dispatch_live_quotes(ctx, store, md, batch))
            if callable(getattr(feed, "ensure", None)) and (wanted := collect_live_wanted_codes(store)):
                feed.ensure(wanted)
    except Exception:  # noqa: BLE001
        pass
    return _router

def _read_legacy_filled_rows(legacy_dir: Path | str | None) -> tuple[Path, Path, list[dict[str, Any]], str | None]:
    env_dir = os.environ.get("PANEL_V2_PAPER_DIR")
    base = Path(legacy_dir).expanduser() if legacy_dir is not None else (Path(env_dir).expanduser() if env_dir else Path(_paths.PAPER_STATE_DIR))
    trades_path = base / "paper_trades.json"
    if not trades_path.is_file():
        return base, trades_path, [], f"旧纸面流水文件不存在: {trades_path}"
    try:
        raw_doc = json.loads(trades_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return base, trades_path, [], f"读取旧流水失败: {exc}"
    trades_raw = raw_doc.get("trades", []) if isinstance(raw_doc, dict) else (raw_doc if isinstance(raw_doc, list) else [])
    filled = [r for r in trades_raw if isinstance(r, dict) and str(r.get("status") or "").upper() in ("FILLED", "PARTIAL")]
    filled.sort(key=lambda r: str(r.get("created_at") or r.get("matched_bar") or ""))
    return base, trades_path, filled, None

def _parse_legacy_row(tr: dict[str, Any], md: SimMarketData) -> dict[str, Any] | None:
    code, side = normalize_ts_code(str(tr.get("ts_code") or tr.get("code") or "")), str(tr.get("side") or "").upper()
    qty, px = int(tr.get("filled_qty") or tr.get("qty") or 0), float(tr.get("filled_price") or tr.get("limit_price") or 0.0)
    if not code or side not in ("BUY", "SELL") or qty <= 0 or px <= 0:
        return None
    ts_str = str(tr.get("created_at") or tr.get("matched_bar") or now_str())
    return {
        "oid": str(tr.get("paper_order_id") or tr.get("order_id") or ""), "code": code, "side": side,
        "qty": qty, "px": px, "ts_str": ts_str, "d8": norm_date8(ts_str[:10]) or today8(),
        "amt": round(float(tr.get("filled_amount") or (qty * px)), 2),
        "name": str(tr.get("name") or md.get_stock_name(code) or code),
        "fee_raw": tr.get("fee"), "note": str(tr.get("note") or ""),
    }

def _legacy_order_obj(oid: str, row: dict[str, Any], tag: str) -> dict[str, Any]:
    return {
        "order_id": oid, "ts": row["ts_str"], "trade_date": row["d8"], "ts_code": row["code"],
        "name": row["name"], "side": row["side"], "qty": row["qty"], "tag": tag, "logic_tag": tag,
    }

def _legacy_decision(oid: str, row: dict[str, Any], tag: str, note: str, *, with_flags: bool = False) -> dict[str, Any]:
    return {
        "order_id": oid, "ts": row["ts_str"], "trade_date": row["d8"], "action": row["side"],
        "ts_code": row["code"], "logic_tag": tag, "mood_tag": "冷静", "note": note,
        **({"discipline_flags": []} if with_flags else {}),
    }

def import_legacy_paper(
    store: SimStore, md: SimMarketData, *,
    target_uid: str | None = None, legacy_dir: Path | str | None = None, create_new: bool = False,
) -> dict[str, Any]:
    """只读导入旧 data/panel_v2/paper/paper_trades.json 历史流水到 sim 模拟盘宇宙（绝不写旧目录）。"""
    _, trades_path, filled_rows, err = _read_legacy_filled_rows(legacy_dir)
    if err is not None:
        return {"ok": False, "error": err, "imported_count": 0, "skipped_count": 0}
    if create_new:
        st = store.create_universe(name=f"旧模拟盘导入 {today8()}", mode="live_paper", initial_cash=DEFAULT_INITIAL_CASH, set_active=True)
    elif target_uid:
        if (st := store.get_universe(target_uid)) is None:
            raise KeyError(f"目标宇宙不存在: {target_uid}")
    else:
        st = ensure_live_universe(store)
    uid = str(st["uid"])
    existing_ids = {str(e["order_id"]) for e in store.load_executions(uid) if isinstance(e, dict) and e.get("order_id")}
    imported = skipped = 0
    for tr in filled_rows:
        row = _parse_legacy_row(tr, md)
        if row is None or (row["oid"] and row["oid"] in existing_ids):
            skipped += 1
            continue
        fees = calc_fees(row["side"], row["amt"], row["code"], st.get("config"))
        fees["total"] = fee_val = round(float(row["fee_raw"] if row["fee_raw"] is not None else fees["total"]), 2)
        oid_eff = row["oid"] or f"leg_{uuid.uuid4().hex[:10]}"
        order_obj = _legacy_order_obj(oid_eff, row, "旧模拟盘导入")
        try:
            if row["side"] == "SELL" and row["code"] not in (st.get("positions") or {}):
                exec_rec = {
                    **order_obj, "price": row["px"], "amount": row["amt"], "fee": fee_val,
                    "commission": fees["commission"], "stamp_duty": fees["stamp_duty"],
                    "transfer_fee": fees["transfer_fee"], "reason": "legacy_paper_import_orphan_sell",
                }
            else:
                exec_rec = apply_fill_to_state(st, order_obj, {
                    "status": "FILLED", "filled_qty": row["qty"], "filled_price": row["px"],
                    "amount": row["amt"], "fees": fees, "slippage_bps": 0.0, "reason": "legacy_paper_import",
                })
        except Exception:  # noqa: BLE001
            skipped += 1
            continue
        store.append_execution(uid, exec_rec)
        store.append_decision(uid, _legacy_decision(oid_eff, row, "旧模拟盘导入", row["note"] or "从旧 paper_trades.json 只读导入"))
        if row["oid"]:
            existing_ids.add(row["oid"])
        imported += 1
    eq, init_c = compute_equity(st), float(st.get("initial_cash") or DEFAULT_INITIAL_CASH)
    st.setdefault("equity_curve", []).append({
        "date": today8(), "time": now_str()[11:19], "equity": eq["equity"], "cash": eq["cash"],
        "market_value": eq["market_value"], "return_pct": round((eq["equity"] / init_c - 1.0) * 100.0, 2) if init_c > 0 else 0.0,
    })
    st = store.save_universe(st, backup=True)
    sync_paper_account_mirror(store, st)
    return {"ok": True, "uid": uid, "imported_count": imported, "skipped_count": skipped, "source_file": str(trades_path), "universe": st}

def load_legacy_paper_executions(md: SimMarketData, *, legacy_dir: Path | str | None = None) -> dict[str, Any]:
    """只读解析旧 data/panel_v2/paper/paper_trades.json 供归因可选聚合（零写入、零副作用）。"""
    base, trades_path, filled_rows, err = _read_legacy_filled_rows(legacy_dir)
    if err is not None:
        return {"available": False, "source_file": str(trades_path), "executions": [], "decisions": [],
                "initial_cash": DEFAULT_INITIAL_CASH, "cash": DEFAULT_INITIAL_CASH, "realized_pnl": 0.0}
    acct_doc: dict[str, Any] = {}
    if (acct_path := base / "paper_account.json").is_file():
        try:
            if isinstance(parsed := json.loads(acct_path.read_text(encoding="utf-8")), dict):
                acct_doc = parsed
        except (OSError, ValueError):
            pass
    execs, decs = [], []
    for idx, tr in enumerate(filled_rows):
        if (row := _parse_legacy_row(tr, md)) is None:
            continue
        oid = row["oid"] or f"leg_{idx + 1}"
        execs.append({
            **_legacy_order_obj(oid, row, "旧模拟盘"), "exec_id": f"leg_{oid}", "price": row["px"],
            "amount": row["amt"], "fee": round(float(row["fee_raw"] or 0.0), 2),
            "source_uid": "paper_legacy", "source_mode": "legacy_paper",
        })
        decs.append(_legacy_decision(oid, row, "旧模拟盘", row["note"], with_flags=True))
    return {
        "available": True, "source_file": str(trades_path), "executions": execs, "decisions": decs,
        "initial_cash": round(float(acct_doc.get("initial_cash") or DEFAULT_INITIAL_CASH), 2),
        "cash": round(float(acct_doc.get("cash") or DEFAULT_INITIAL_CASH), 2),
        "realized_pnl": round(float(acct_doc.get("realized_pnl") or 0.0), 2),
    }
