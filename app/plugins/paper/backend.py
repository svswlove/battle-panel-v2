# -*- coding: utf-8 -*-
"""paper 插件后端：纸面交易 HTTP 薄壳（mount=root）。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.core.contract import get_hook, get_sim_context, is_replay
from app.shared.plugin_kit import load_sibling_module

_TZ_SH = timezone(timedelta(hours=8))


def _now_beijing() -> datetime:
    return datetime.now(_TZ_SH).replace(tzinfo=None)


views = load_sibling_module(__file__, __package__ or "", "paper", "views")
_orders = load_sibling_module(__file__, __package__ or "", "paper", "orders")
_service = load_sibling_module(__file__, __package__ or "", "paper", "service")
PaperOrderError = _orders.PaperOrderError


def _clock_now(ctx: Any = None) -> datetime:
    if ctx is not None:
        st_fn = getattr(getattr(ctx, "trade_clock", None), "status", None)
        if callable(st_fn):
            try:
                now_s = (st_fn() or {}).get("now")
                if isinstance(now_s, str) and now_s:
                    return datetime.strptime(now_s, "%Y-%m-%d %H:%M:%S")
            except Exception:  # noqa: BLE001
                pass
        eff_fn = getattr(getattr(ctx, "sim", None), "effective_now", None)
        if callable(eff_fn):
            try:
                dt = eff_fn()
                if isinstance(dt, datetime):
                    return dt
            except Exception:  # noqa: BLE001
                pass
    if is_replay():
        sc = get_sim_context()
        d8, hms = str(getattr(sc, "as_of_date", "") or ""), str(getattr(sc, "as_of_time", "") or "") or "15:00:00"
        if len(d8) == 8 and d8.isdigit():
            try:
                return datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S")
            except ValueError:
                pass
    return datetime.now()


def _now_str(ctx: Any = None) -> str:
    return _clock_now(ctx).strftime("%Y-%m-%d %H:%M:%S")


def _today8(ctx: Any = None) -> str:
    return _clock_now(ctx).strftime("%Y%m%d")


def _http_error(exc: PaperOrderError) -> HTTPException:
    status = int(getattr(exc, "status", 422) or 422)
    code = getattr(exc, "code", "") or ""
    return HTTPException(status_code=status, detail=f"{exc}（{code}）" if code else str(exc))


def _to_ts_code(ctx: Any, raw: Any) -> Optional[str]:
    try:
        return ctx.quotes.to_ts_code(str(raw or ""))
    except Exception:  # noqa: BLE001
        return None


def _names(ctx: Any) -> Dict[str, str]:
    try:
        doc = ctx.json_read("stock_names")
        table = doc.get("names") if isinstance(doc, dict) else None
        return {str(k): str(v) for k, v in table.items()} if isinstance(table, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _frozen_by_code(svc: Any, codes: List[str]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for code in codes:
        try:
            out[code] = int(svc.frozen_qty(code) or 0)
        except Exception:  # noqa: BLE001
            out[code] = 0
    return out


def _order_metrics(ctx: Any, codes: List[str]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for code in codes:
        try:
            glb = ctx.quotes.normalize(code)
            got = (ctx.quotes.order_metrics(glb) or {}) if glb else {}
            out[code] = {"atr14": got.get("atr14"), "ma5": got.get("ma5")}
        except Exception:  # noqa: BLE001
            out[code] = {"atr14": None, "ma5": None}
    return out


def _quote_brief(quotes: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {str(c): {"last": q.get("last"), "quote_time": q.get("quote_time"),
                     "fresh": q.get("fresh"), "src": q.get("src")}
            for c, q in (quotes or {}).items() if isinstance(q, dict)}


def _make_session_ok(ctx: Any):
    holder: Dict[str, Any] = {}

    def _session_ok() -> bool:
        sim = getattr(ctx, "sim", None)
        if sim is not None and callable(getattr(sim, "is_replay", None)) and sim.is_replay():
            now = _clock_now(ctx)
            hm = now.hour * 60 + now.minute
            if not ((570 <= hm < 690) or (780 <= hm < 900)):
                return False
            tc = getattr(ctx, "trade_clock", None)
            if tc is not None and callable(getattr(tc, "is_trading_day", None)):
                try:
                    return bool(tc.is_trading_day(now.date()))
                except Exception:  # noqa: BLE001
                    return now.date().weekday() < 5
            return now.date().weekday() < 5

        now = _now_beijing()
        today_d = now.date()
        hm = now.hour * 60 + now.minute
        if today_d.weekday() >= 5 or not ((570 <= hm < 690) or (780 <= hm < 900)):
            return False
        if (cached := holder.get("wd")) is not None and cached[0] == today_d:
            return cached[1]
        res = None
        tc = getattr(ctx, "trade_clock", None)
        if tc is not None and callable(getattr(tc, "is_trading_day", None)):
            try:
                res = bool(tc.is_trading_day(today_d))
            except Exception:  # noqa: BLE001
                res = None
        if res is None:
            try:
                facade = holder.setdefault("q", ctx.quotes)
                res = facade.call("workdays.is_workday", today_d)
            except Exception:  # noqa: BLE001
                return True
        res = (today_d.weekday() < 5) if res is None else bool(res)
        holder["wd"] = (today_d, res)
        return res

    return _session_ok


def _merged_wanted_codes(ctx: Any) -> List[str]:
    codes: set[str] = set()
    for fn in (lambda: ctx.paper.wanted_codes(), get_hook("sim.live_wanted_codes")):
        if callable(fn):
            try:
                codes.update(str(c) for c in (fn() or []) if c)
            except Exception:  # noqa: BLE001
                pass
    return sorted(codes)


def _wire(ctx: Any) -> None:
    svc = ctx.paper
    codes = _merged_wanted_codes(ctx)
    try:
        ctx.feed.set_interest_provider(lambda: _merged_wanted_codes(ctx))
        ctx.feed.ensure(codes)
        ctx.feed.add_listener(lambda batch: ctx.paper.on_quotes(batch))
    except Exception:  # noqa: BLE001
        ctx.logger.warning("paper 插件：feed 装配失败（条件单不会自动触发）", exc_info=True)
    try:
        svc._session_ok = _make_session_ok(ctx)
    except Exception:  # noqa: BLE001
        ctx.logger.warning("paper 插件：交易日历装配失败（退化为工作日+时段）", exc_info=True)
    if getattr(svc, "signal_provider", None) is None:
        svc.signal_provider = None


def _load_trades_safe(svc: Any) -> List[Dict[str, Any]]:
    try:
        broker = getattr(svc, "broker", None)
        if broker is not None and callable(getattr(broker, "load_trades", None)):
            return broker.load_trades() or []
        if callable(getattr(svc, "load_trades", None)):
            return svc.load_trades() or []
    except Exception:  # noqa: BLE001
        pass
    return []


def _drive_pending(svc: Any) -> None:
    fn = getattr(svc, "maybe_drive_pending", None)
    if callable(fn):
        fn()


class OrderPlaceBody(BaseModel):
    code: str
    side: str = "buy"
    qty: int
    price: Optional[float] = None
    limit_price: Optional[float] = None
    order_type: str = "limit"
    name: str = ""
    note: str = ""


class OrderCancelBody(BaseModel):
    order_id: str


class ConditionAddBody(BaseModel):
    code: str
    type: str
    qty: int
    trigger_price: Optional[float] = None
    pct: Optional[float] = None
    amount: Optional[float] = None
    order_type: str = "market"
    limit_price: Optional[float] = None
    side: Optional[str] = None
    at: Optional[str] = None
    valid_until: Optional[str] = None
    group: Optional[str] = None
    confirm_count: int = 1
    buffer_atr: Optional[float] = None
    signal: Optional[str] = None
    target: Optional[str] = None
    tol: Optional[float] = None
    name: str = ""
    note: str = ""


class ConditionCancelBody(BaseModel):
    cond_id: str


def _safe_attr(obj: Any, attr: str) -> Any:
    try:
        return getattr(obj, attr, None)
    except Exception:  # noqa: BLE001
        return None


def register(ctx: Any) -> APIRouter:
    _service.bind_runtime(quotes=_safe_attr(ctx, "quotes"), feed=_safe_attr(ctx, "feed"), trade_clock=_safe_attr(ctx, "trade_clock"))
    if callable(reg_hook := getattr(ctx, "register_hook", None)):
        reg_hook("paper.service", _service.get_service)
    _wire(ctx)
    router = APIRouter()

    @router.post("/order/place")
    def order_place(body: OrderPlaceBody) -> Dict[str, Any]:
        svc = ctx.paper
        code = _to_ts_code(ctx, body.code)
        eff_price = body.price if body.price is not None else body.limit_price
        try:
            res = svc.place(code or body.code, body.side, body.qty, price=eff_price, order_type=body.order_type,
                            quote=svc.quote_for(code) if code else {}, source="manual", name=body.name, note=body.note)
        except PaperOrderError as exc:
            raise _http_error(exc)
        return {"ok": True, "order": res.get("order") or {}, "warnings": res.get("warnings") or [],
                "account": res.get("account") or {}, "mode": svc.trade_mode()}

    @router.post("/order/cancel")
    def order_cancel(body: OrderCancelBody) -> Dict[str, Any]:
        try:
            res = ctx.paper.cancel_order(body.order_id)
        except PaperOrderError as exc:
            raise _http_error(exc)
        return {"ok": True, "order_id": res.get("order_id"), "status": res.get("status")}

    @router.get("/order/list")
    def order_list(date: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        svc = ctx.paper
        if date is None:
            _drive_pending(svc)
        conds, acc = svc.list_conditions(), svc.account_view()
        codes = {c["code"] for c in conds if isinstance(c, dict) and c.get("status") == "ACTIVE" and c.get("code")} | set((acc.get("positions") or {}).keys())
        return {"ok": True, "mode": svc.trade_mode(), "date": date or _today8(ctx),
                "orders": svc.list_orders(date), "conditions": conds, "account": acc, "metrics": _order_metrics(ctx, sorted(codes))}

    @router.post("/condition/add")
    def condition_add(body: ConditionAddBody) -> Dict[str, Any]:
        svc = ctx.paper
        code = _to_ts_code(ctx, body.code) or body.code
        try:
            rec = svc.add_condition(
                code, body.type, body.qty, trigger_price=body.trigger_price, pct=body.pct, amount=body.amount,
                order_type=body.order_type, limit_price=body.limit_price, side=body.side, at=body.at,
                valid_until=body.valid_until, group=body.group, confirm_count=body.confirm_count,
                buffer_atr=body.buffer_atr, signal=body.signal, target=body.target, tol=body.tol,
                quote=svc.quote_for(code), name=body.name, note=body.note,
            )
        except PaperOrderError as exc:
            raise _http_error(exc)
        return {"ok": True, "condition": rec}

    @router.post("/condition/cancel")
    def condition_cancel(body: ConditionCancelBody) -> Dict[str, Any]:
        try:
            return {"ok": True, "condition": ctx.paper.cancel_condition(body.cond_id)}
        except PaperOrderError as exc:
            raise _http_error(exc)

    @router.get("/condition/list")
    def condition_list(code: Optional[str] = Query(default=None), status: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        return {"ok": True, "conditions": ctx.paper.list_conditions(code=code, status=status)}

    @router.post("/condition/evaluate")
    def condition_evaluate(force: int = Query(default=0)) -> Dict[str, Any]:
        svc = ctx.paper
        codes = {c["code"] for c in svc.list_conditions(status="ACTIVE") if isinstance(c, dict) and c.get("code")}
        codes.update(str(o.get("ts_code") or o.get("code")) for o in svc.list_orders()
                     if isinstance(o, dict) and str(o.get("status")) in ("REPORTED", "PARTIAL") and (o.get("ts_code") or o.get("code")))
        quotes = svc.quote_map(sorted(codes))
        res = svc.evaluate(quotes, force=bool(force)) or {}
        return {"ok": True, "triggered": res.get("triggered") or [], "cancelled": res.get("cancelled") or [],
                "expired": res.get("expired") or [], "filled": svc.match_pending(quotes) or [], "quotes": _quote_brief(quotes)}

    @router.get("/paper_account")
    def paper_account() -> Dict[str, Any]:
        svc = ctx.paper
        _drive_pending(svc)
        sim = getattr(ctx, "sim", None)
        if sim is not None and callable(getattr(sim, "is_replay", None)) and sim.is_replay():
            has_fn = getattr(svc, "has_account", None)
            if not (bool(has_fn()) if callable(has_fn) else bool(svc.account())):
                raise HTTPException(status_code=404, detail="纸面账本未生成（尚无纸面成交）")
        elif not _service.service_status(svc)["files"]["account"]:
            raise HTTPException(status_code=404, detail="纸面账本未生成（尚无纸面成交）")
        acct = svc.account() or {}
        positions = acct.get("positions") or {}
        quotes = views.quote_records(svc.valuation_quote_map(list(positions.keys())))
        rows_in = []
        for code, p in positions.items():
            row = dict(p) if isinstance(p, dict) else {}
            try:
                row["available_qty"] = int(svc.available_qty(code))
            except Exception:  # noqa: BLE001
                pass
            rows_in.append((code, row))
        return views.build_paper_account(acct, rows_in, quotes, _names(ctx), now=_now_str(ctx), trades_all=_load_trades_safe(svc))

    @router.get("/ledger")
    def ledger(mode: str = Query(default="paper")) -> Dict[str, Any]:
        if mode not in ("paper", "live"):
            raise HTTPException(status_code=400, detail=f"非法 mode：{mode!r}（paper/live）")
        if mode == "live":
            return {"ok": False, "mode": "live", "error": "paper-only: 实盘账本请在旧 8800 查看"}
        svc = ctx.paper
        _drive_pending(svc)
        acct, trades_all = svc.account() or {}, _load_trades_safe(svc)
        positions, today8 = acct.get("positions") or {}, _today8(ctx)
        sold_today = {
            str(t.get("ts_code") or "") for t in trades_all
            if isinstance(t, dict) and str(t.get("status") or "") in ("FILLED", "PARTIAL")
            and str(t.get("side") or "").upper() == "SELL"
            and str(t.get("created_at") or "")[:10].replace("-", "") == today8 and t.get("ts_code")
        }
        q_codes = list(positions.keys()) + [c for c in sorted(sold_today) if c not in positions]
        return views.build_ledger(
            acct, trades_all, svc.list_conditions(), svc.list_orders(),
            views.quote_records(svc.valuation_quote_map(q_codes)), _names(ctx),
            frozen_cash=svc.frozen_cash(), frozen_by_code=_frozen_by_code(svc, list(positions.keys())), now=_now_str(ctx),
        )

    @router.get("/trades/{ts_code}")
    def trades(ts_code: str, days: int = Query(default=60)) -> Dict[str, Any]:
        code = _to_ts_code(ctx, ts_code)
        if not code:
            raise HTTPException(status_code=400, detail=f"非法 ts_code：{ts_code!r}（需 6 位代码.SH/SZ/BJ）")
        try:
            days_i = int(days)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"非法 days：{days!r}（需整数）")
        svc = ctx.paper
        cost_paper = views.valid_cost(((svc.account() or {}).get("positions") or {}).get(code, {}).get("cost_price"))
        real_snap = _real_ledger_for_code(code)
        real_trades = real_snap.get("trades") if isinstance(real_snap.get("trades"), list) else []
        return views.build_trades_payload(
            code, days_i, _load_trades_safe(svc), _today8(ctx),
            cost_paper=cost_paper, cost_live=_cost_live(ctx, code, real_snap=real_snap), real_trades=real_trades,
        )

    @router.get("/paper/feed/status")
    def feed_status() -> Dict[str, Any]:
        return ctx.feed.status()

    return router


def _real_ledger_for_code(code: str) -> Dict[str, Any]:
    fn = get_hook("real_ledger.for_code")
    if not callable(fn):
        return {}
    try:
        res = fn(code)
        return res if isinstance(res, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _cost_live(ctx: Any, code: str, real_snap: Optional[Dict[str, Any]] = None) -> Optional[float]:
    snap = real_snap if isinstance(real_snap, dict) else _real_ledger_for_code(code)
    if (hook_cost := views.valid_cost(snap.get("cost_price"))) is not None:
        return hook_cost
    try:
        doc = ctx.panel_json("real_positions")
    except Exception:  # noqa: BLE001
        return None
    target = str(code or "").upper()
    for row in ((doc or {}).get("positions") or []):
        if isinstance(row, dict) and str(row.get("code") or "").upper() == target:
            return views.valid_cost(row.get("cost_price"))
    return None
