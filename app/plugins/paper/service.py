# -*- coding: utf-8 -*-
"""纸面服务的进程单例装配与行情门面挂载（只做装配，不做业务）。"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Optional

from app.core import paths as _core_paths
from app.plugins.paper import state
from app.plugins.paper.broker import PaperBroker
from app.plugins.paper.orders import PaperOrderService
from app.shared.live_overlay import build_quote_index, lookup_quote
from app.shared.values import is_finite

__all__ = ["bind_runtime", "build_service", "get_service", "reset_service", "service_status", "wanted_codes"]

_singleton: Optional[PaperOrderService] = None
_lock = threading.Lock()
_BOUND_QUOTES = _BOUND_FEED = _BOUND_TRADE_CLOCK = None
_COND_WATCH_MAX_AGE_S = 30.0
_COND_WATCH_CACHE: Dict[str, Any] = {"at": 0.0, "alive": False}


def _quiet(fn: Callable[[], Any], default: Any = None) -> Any:
    try:
        return fn()
    except Exception:
        return default


def bind_runtime(*, quotes: Any = None, feed: Any = None, trade_clock: Any = None) -> None:
    global _BOUND_QUOTES, _BOUND_FEED, _BOUND_TRADE_CLOCK
    if quotes is not None:
        _BOUND_QUOTES = quotes
    if feed is not None:
        _BOUND_FEED = feed
    if trade_clock is not None:
        _BOUND_TRADE_CLOCK = trade_clock


def build_service(state_dir: Optional[Any] = None, initial_cash: float = state.INITIAL_CASH,
                  session_ok=None, close_price_provider=None, name_resolver=None, alert_sink=None) -> PaperOrderService:
    from app.plugins.paper.signal_provider import make_signal_provider  # noqa: PLC0415
    paths = state.get_paths(state_dir)
    broker = PaperBroker(state_dir=paths.root, initial_cash=initial_cash, close_price_provider=close_price_provider,
                         name_resolver=name_resolver, alert_sink=alert_sink)
    svc = PaperOrderService(broker=broker, state_dir=paths.root, session_ok=session_ok)
    svc.signal_provider = make_signal_provider(quotes_module=lambda: _BOUND_QUOTES)
    return svc


def get_service() -> PaperOrderService:
    global _singleton
    if _singleton is None:
        with _lock:
            if _singleton is None:
                _singleton = build_service()
    return _singleton


def reset_service() -> None:
    global _singleton
    with _lock:
        _singleton = None


def service_status(svc: Optional[PaperOrderService] = None) -> Dict[str, Any]:
    s = svc or get_service()
    p = state.get_paths(s.state_dir)
    return {"mode": s.trade_mode(), "live_order_enabled": s.live_order_enabled(), "state_dir": str(p.root),
            "files": {k: getattr(p, k).exists() for k in ("account", "trades", "conditions", "freeze", "kill_switch")}}


def wanted_codes(svc: Optional[PaperOrderService] = None) -> List[str]:
    return (svc or get_service()).wanted_codes()


def _pos_float(v: Any) -> Optional[float]:
    return float(v) if (is_finite(v) and float(v) > 0) else None


def _enrich_open_price(code: str, q: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(q, dict) or not q or _pos_float(q.get("open")) or _BOUND_QUOTES is None:
        return q
    open_px = _quiet(lambda: _pos_float(getattr(_BOUND_QUOTES.depth(_BOUND_QUOTES.normalize(code)), "open_price", None)))
    if open_px is None:
        lq = _quiet(lambda: _BOUND_QUOTES.live_quote(code) or {}, {})
        open_px = _pos_float(lq.get("open")) if isinstance(lq, dict) else None
    return {**q, "open": round(open_px, 3)} if open_px else q


def _quote_for(self: PaperOrderService, ts_code: str) -> Dict[str, Any]:
    if not (code := str(ts_code or "").strip()):
        return {}
    for src in (_BOUND_FEED, _BOUND_QUOTES):
        if src is not None and isinstance(q := _quiet(lambda s=src: s.order_quote(code)), dict) and q:
            return _enrich_open_price(code, q)
    return {}


def _quote_map(self: PaperOrderService, codes: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for raw in ([codes] if isinstance(codes, str) else (codes or ())):
        if (key := str(raw or "").strip()) and isinstance(q := _quiet(lambda k=key: self.quote_for(k)), dict) and q:
            out[key] = q
    return out


def _make_quote_entry(price: float, pre: Optional[float], chg_raw: Any, qt: Any, fresh: bool, src: str) -> Dict[str, Any]:
    last_r, pre_r = round(price, 4), (round(pre, 4) if pre else None)
    chg = round(float(chg_raw), 4) if is_finite(chg_raw) else (round((last_r - pre_r) / pre_r * 100.0, 4) if pre_r else None)
    return {"last": last_r, "pre_close": pre_r, "change_pct": chg, "quote_time": qt, "fresh": fresh, "src": src}


def _valuation_quote_map(self: PaperOrderService, codes: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    key_list = [k for c in ([codes] if isinstance(codes, str) else (codes or ())) if (k := str(c or "").strip())]
    if not key_list:
        return {}
    if (type(self).quote_for is not _quote_for) or ("quote_for" in getattr(self, "__dict__", {})):
        return self.quote_map(key_list)
    out: Dict[str, Dict[str, Any]] = {}
    if callable(live_fn := getattr(_BOUND_QUOTES, "live_quotes_map", None)):
        try:
            live_map = live_fn(key_list, include_etf=True, wait_s=0.5) or {}
        except TypeError:
            live_map = _quiet(lambda: live_fn(key_list, include_etf=True) or {}, {})
        except Exception:
            live_map = {}
        if not live_map and callable(exp_fn := getattr(_BOUND_TRADE_CLOCK, "expected_data_date8", None)):
            if exp8 := _quiet(exp_fn):
                live_map = _quiet(lambda: live_fn(key_list, include_etf=True, allow_fetch=False, for_date=str(exp8)) or {}, {})
        if isinstance(live_map, dict) and live_map:
            q_idx = build_quote_index(live_map)
            for key in key_list:
                if isinstance(rec := lookup_quote(q_idx, key), dict) and (price := _pos_float(rec.get("price"))):
                    chg_raw = rec.get("change_pct") if is_finite(rec.get("change_pct")) else rec.get("pct")
                    out[key] = _make_quote_entry(price, _pos_float(rec.get("pre_close")), chg_raw,
                                                 rec.get("quote_time") or rec.get("asof"), True, str(rec.get("source") or "eltdx:live_hub"))
    if callable(snap_fn := getattr(_BOUND_FEED, "snapshot", None)) and isinstance(snap := _quiet(lambda: snap_fn(key_list) or {}, {}), dict):
        for key in key_list:
            q = snap.get(key)
            if isinstance(q, dict) and is_finite(q.get("age_s")) and float(q["age_s"]) <= 5.0 and (last := _pos_float(q.get("last"))):
                base = out.get(key) or {}
                pre_v = _pos_float(q.get("pre_close")) or _pos_float(base.get("pre_close"))
                out[key] = _make_quote_entry(last, pre_v, None if pre_v else base.get("change_pct"),
                                             q.get("quote_time") or base.get("quote_time"),
                                             bool(q.get("fresh", True)), str(q.get("src") or "qmt"))
    for key in key_list:
        if key not in out and isinstance(q := _quiet(lambda k=key: self.quote_for(k)), dict) and q:
            out[key] = q
    return out


def _cond_watch_heartbeat_file():
    return _core_paths.OUT_DIR / "cond_watch_heartbeat.json"


def _cond_watch_alive(now: Optional[float] = None) -> bool:
    now = time.time() if now is None else float(now)
    if now - float(_COND_WATCH_CACHE["at"]) < 3.0:
        return bool(_COND_WATCH_CACHE["alive"])
    if isinstance(hb := state.read_json(_cond_watch_heartbeat_file(), None), dict):
        ts = _quiet(lambda: float(hb.get("ts") or 0), 0.0)
        alive = bool(hb.get("ok")) and 0.0 <= now - ts < _COND_WATCH_MAX_AGE_S
        _COND_WATCH_CACHE.update(at=now, alive=alive)
        return alive
    if _COND_WATCH_CACHE["alive"] and now - float(_COND_WATCH_CACHE["at"]) < _COND_WATCH_MAX_AGE_S:
        return True
    _COND_WATCH_CACHE.update(at=now, alive=False)
    return False


def _audit_quiet(self: PaperOrderService, event: str, detail: str) -> None:
    _quiet(lambda: state.audit(event, detail, root=self.state_dir))


def _run_eval_and_match(self: PaperOrderService, qmap: Dict[str, Dict[str, Any]], prefix: str) -> None:
    for fn, ev in ((self.evaluate, f"{prefix}.evaluate_error"), (self.match_pending, f"{prefix}.match_pending_error")):
        try:
            fn(qmap)
        except Exception as exc:
            _audit_quiet(self, ev, f"{type(exc).__name__}: {exc}")


def _on_quotes(self: PaperOrderService, quotes: Dict[str, Dict[str, Any]]) -> None:
    if not isinstance(quotes, dict) or not quotes:
        return
    if _cond_watch_alive():
        if not getattr(self, "_cond_watch_yield_logged", False):
            self._cond_watch_yield_logged = True
            _audit_quiet(self, "feed.yield_to_cond_watch", "cond_watch 心跳新鲜：面板让位，条件单由独立进程评估")
        return
    if getattr(self, "_cond_watch_yield_logged", False):
        self._cond_watch_yield_logged = False
        _audit_quiet(self, "feed.resume_after_cond_watch", "cond_watch 心跳缺失/过期：面板恢复评估")
    if usable := {str(k): q for k, q in quotes.items() if isinstance(q, dict) and _pos_float(q.get("last"))}:
        _run_eval_and_match(self, usable, "feed")


def _maybe_drive_pending(self: PaperOrderService, throttle_s: float = 2.0) -> None:
    if not self._session_ok() or _cond_watch_alive():
        return
    codes = ({str(r["ts_code"]) for r in self._trades() if isinstance(r, dict) and str(r.get("status") or "") in ("REPORTED", "PARTIAL") and r.get("ts_code")}
             | {str(c["code"]) for c in (self._load_cond().get("orders") or []) if isinstance(c, dict) and str(c.get("status") or "") == "ACTIVE" and c.get("code")})
    if not codes or (throttle_s > 0 and (time.monotonic() - float(getattr(self, "_last_drive_mono", 0.0) or 0.0)) < throttle_s):
        return
    self._last_drive_mono = time.monotonic()
    try:
        if qmap := self.quote_map(sorted(codes)):
            _run_eval_and_match(self, qmap, "poll")
    except Exception as exc:
        _audit_quiet(self, "poll.drive_error", f"{type(exc).__name__}: {exc}")


PaperOrderService.quote_for = _quote_for                      # type: ignore[attr-defined]
PaperOrderService.quote_map = _quote_map                      # type: ignore[attr-defined]
PaperOrderService.valuation_quote_map = _valuation_quote_map  # type: ignore[attr-defined]
PaperOrderService.on_quotes = _on_quotes                      # type: ignore[attr-defined]
PaperOrderService.maybe_drive_pending = _maybe_drive_pending  # type: ignore[attr-defined]
