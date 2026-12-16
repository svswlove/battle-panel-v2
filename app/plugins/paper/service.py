# -*- coding: utf-8 -*-
"""纸面服务的进程单例装配与行情门面挂载（只做装配，不做业务）。"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, Iterable, List, Optional

from app.core import paths as _core_paths
from app.plugins.paper import state
from app.plugins.paper.broker import PaperBroker
from app.plugins.paper.orders import PaperOrderService
from app.shared.live_overlay import build_quote_index, lookup_quote
from app.shared.values import is_finite

__all__ = ["bind_runtime", "build_service", "get_service", "reset_service", "service_status", "wanted_codes"]

_singleton: Optional[PaperOrderService] = None
_lock = threading.Lock()
_BOUND_QUOTES: Any = None
_BOUND_FEED: Any = None
_BOUND_TRADE_CLOCK: Any = None

_COND_WATCH_MAX_AGE_S = 30.0
_COND_WATCH_CACHE: Dict[str, Any] = {"at": 0.0, "alive": False}


def bind_runtime(*, quotes: Any = None, feed: Any = None, trade_clock: Any = None) -> None:
    """注入行情/推送/交易日历门面。"""
    global _BOUND_QUOTES, _BOUND_FEED, _BOUND_TRADE_CLOCK
    if quotes is not None:
        _BOUND_QUOTES = quotes
    if feed is not None:
        _BOUND_FEED = feed
    if trade_clock is not None:
        _BOUND_TRADE_CLOCK = trade_clock


def build_service(state_dir: Optional[Any] = None,
                  initial_cash: float = state.INITIAL_CASH,
                  session_ok=None, close_price_provider=None,
                  name_resolver=None, alert_sink=None) -> PaperOrderService:
    from app.plugins.paper.signal_provider import make_signal_provider  # noqa: PLC0415
    paths = state.get_paths(state_dir)
    broker = PaperBroker(state_dir=paths.root, initial_cash=initial_cash,
                         close_price_provider=close_price_provider,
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
    return {
        "mode": s.trade_mode(),
        "live_order_enabled": s.live_order_enabled(),
        "state_dir": str(p.root),
        "files": {k: getattr(p, k).exists() for k in ("account", "trades", "conditions", "freeze", "kill_switch")},
    }


def wanted_codes(svc: Optional[PaperOrderService] = None) -> List[str]:
    return (svc or get_service()).wanted_codes()


def _pos_float(v: Any) -> Optional[float]:
    return float(v) if (is_finite(v) and float(v) > 0) else None


def _enrich_open_price(code: str, q: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(q, dict) or not q or _pos_float(q.get("open")) or _BOUND_QUOTES is None:
        return q
    open_px = None
    try:
        norm_fn, depth_fn = getattr(_BOUND_QUOTES, "normalize", None), getattr(_BOUND_QUOTES, "depth", None)
        if callable(norm_fn) and callable(depth_fn):
            glb = norm_fn(code)
            rec = depth_fn(glb) if glb else None
            open_px = _pos_float(getattr(rec, "open_price", None)) if rec is not None else None
    except Exception:
        pass
    if open_px is None:
        try:
            lq_fn = getattr(_BOUND_QUOTES, "live_quote", None)
            lq = (lq_fn(code) or {}) if callable(lq_fn) else {}
            open_px = _pos_float(lq.get("open")) if isinstance(lq, dict) else None
        except Exception:
            pass
    if open_px:
        return {**q, "open": round(open_px, 3)}
    return q


def _quote_for(self: PaperOrderService, ts_code: str) -> Dict[str, Any]:
    code = str(ts_code or "").strip()
    if not code:
        return {}
    for src in (_BOUND_FEED, _BOUND_QUOTES):
        if src is None:
            continue
        try:
            q = src.order_quote(code)
            if isinstance(q, dict) and q:
                return _enrich_open_price(code, q)
        except Exception:
            pass
    return {}


def _quote_map(self: PaperOrderService, codes: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    if isinstance(codes, str):
        codes = [codes]
    out: Dict[str, Dict[str, Any]] = {}
    for code in codes or ():
        key = str(code or "").strip()
        if not key:
            continue
        try:
            q = self.quote_for(key)
        except Exception:
            continue
        if isinstance(q, dict) and q:
            out[key] = q
    return out


def _valuation_quote_map(self: PaperOrderService, codes: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    if isinstance(codes, str):
        codes = [codes]
    key_list = [str(c or "").strip() for c in (codes or ()) if str(c or "").strip()]
    if not key_list:
        return {}
    if (type(self).quote_for is not _quote_for) or ("quote_for" in getattr(self, "__dict__", {})):
        return self.quote_map(key_list)

    out: Dict[str, Dict[str, Any]] = {}
    live_fn = getattr(_BOUND_QUOTES, "live_quotes_map", None) if _BOUND_QUOTES is not None else None
    if callable(live_fn):
        live_map: Dict[str, Any] = {}
        try:
            live_map = live_fn(key_list, include_etf=True, wait_s=0.5) or {}
        except TypeError:
            try:
                live_map = live_fn(key_list, include_etf=True) or {}
            except Exception:
                live_map = {}
        except Exception:
            live_map = {}
        if not live_map and _BOUND_TRADE_CLOCK is not None:
            exp_fn = getattr(_BOUND_TRADE_CLOCK, "expected_data_date8", None)
            if callable(exp_fn):
                try:
                    exp8 = exp_fn()
                    if exp8:
                        live_map = live_fn(key_list, include_etf=True, allow_fetch=False, for_date=str(exp8)) or {}
                except Exception:
                    live_map = {}
        if isinstance(live_map, dict) and live_map:
            q_idx = build_quote_index(live_map)
            for key in key_list:
                rec = lookup_quote(q_idx, key)
                price = _pos_float(rec.get("price")) if isinstance(rec, dict) else None
                if not price:
                    continue
                pre = _pos_float(rec.get("pre_close"))
                pre_r = round(pre, 4) if pre else None
                chg_raw = rec.get("change_pct") if is_finite(rec.get("change_pct")) else rec.get("pct")
                chg = round(float(chg_raw), 4) if is_finite(chg_raw) else (
                    round((price - pre_r) / pre_r * 100.0, 4) if pre_r else None)
                out[key] = {
                    "last": round(price, 4), "pre_close": pre_r, "change_pct": chg,
                    "quote_time": rec.get("quote_time") or rec.get("asof"),
                    "fresh": True, "src": str(rec.get("source") or "eltdx:live_hub"),
                }

    snap_fn = getattr(_BOUND_FEED, "snapshot", None) if _BOUND_FEED is not None else None
    if callable(snap_fn):
        try:
            snap = snap_fn(key_list) or {}
        except Exception:
            snap = {}
        if isinstance(snap, dict):
            for key in key_list:
                q = snap.get(key)
                if not isinstance(q, dict) or not is_finite(q.get("age_s")) or float(q["age_s"]) > 5.0:
                    continue
                last = _pos_float(q.get("last"))
                if not last:
                    continue
                last_r = round(last, 4)
                base = out.get(key) or {}
                pre_v = _pos_float(q.get("pre_close")) or _pos_float(base.get("pre_close"))
                pre_r = round(pre_v, 4) if pre_v else None
                chg = round((last_r - pre_r) / pre_r * 100.0, 4) if pre_r else base.get("change_pct")
                out[key] = {
                    "last": last_r, "pre_close": pre_r, "change_pct": chg,
                    "quote_time": q.get("quote_time") or base.get("quote_time"),
                    "fresh": bool(q.get("fresh", True)), "src": str(q.get("src") or "qmt"),
                }

    for key in key_list:
        if key not in out:
            try:
                q = self.quote_for(key)
                if isinstance(q, dict) and q:
                    out[key] = q
            except Exception:
                pass
    return out


def _cond_watch_heartbeat_file():
    return _core_paths.OUT_DIR / "cond_watch_heartbeat.json"


def _cond_watch_alive(now: Optional[float] = None) -> bool:
    now = time.time() if now is None else float(now)
    if now - float(_COND_WATCH_CACHE["at"]) < 3.0:
        return bool(_COND_WATCH_CACHE["alive"])
    hb = state.read_json(_cond_watch_heartbeat_file(), None)
    if isinstance(hb, dict):
        try:
            ts = float(hb.get("ts") or 0)
        except (TypeError, ValueError):
            ts = 0.0
        alive = bool(hb.get("ok")) and 0.0 <= now - ts < _COND_WATCH_MAX_AGE_S
        _COND_WATCH_CACHE.update(at=now, alive=alive)
        return alive
    if _COND_WATCH_CACHE["alive"] and now - float(_COND_WATCH_CACHE["at"]) < _COND_WATCH_MAX_AGE_S:
        return True
    _COND_WATCH_CACHE.update(at=now, alive=False)
    return False


def _audit_quiet(self: PaperOrderService, event: str, detail: str) -> None:
    try:
        state.audit(event, detail, root=self.state_dir)
    except Exception:
        pass


def _run_eval_and_match(self: PaperOrderService, qmap: Dict[str, Dict[str, Any]], prefix: str) -> None:
    for fn, ev in ((self.evaluate, f"{prefix}.evaluate_error"), (self.match_pending, f"{prefix}.match_pending_error")):
        try:
            fn(qmap)
        except Exception as exc:
            _audit_quiet(self, ev, "%s: %s" % (type(exc).__name__, exc))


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
    usable = {str(k): q for k, q in quotes.items() if isinstance(q, dict) and _pos_float(q.get("last"))}
    if usable:
        _run_eval_and_match(self, usable, "feed")


def _maybe_drive_pending(self: PaperOrderService, throttle_s: float = 2.0) -> None:
    if not self._session_ok() or _cond_watch_alive():
        return
    codes = {
        str(r["ts_code"]) for r in self._trades()
        if isinstance(r, dict) and str(r.get("status") or "") in ("REPORTED", "PARTIAL") and r.get("ts_code")
    } | {
        str(c["code"]) for c in (self._load_cond().get("orders") or [])
        if isinstance(c, dict) and str(c.get("status") or "") == "ACTIVE" and c.get("code")
    }
    if not codes:
        return
    now_m = time.monotonic()
    if throttle_s > 0 and (now_m - float(getattr(self, "_last_drive_mono", 0.0) or 0.0)) < throttle_s:
        return
    self._last_drive_mono = now_m
    try:
        qmap = self.quote_map(sorted(codes))
        if qmap:
            _run_eval_and_match(self, qmap, "poll")
    except Exception as exc:
        _audit_quiet(self, "poll.drive_error", "%s: %s" % (type(exc).__name__, exc))


PaperOrderService.quote_for = _quote_for                      # type: ignore[attr-defined]
PaperOrderService.quote_map = _quote_map                      # type: ignore[attr-defined]
PaperOrderService.valuation_quote_map = _valuation_quote_map  # type: ignore[attr-defined]
PaperOrderService.on_quotes = _on_quotes                      # type: ignore[attr-defined]
PaperOrderService.maybe_drive_pending = _maybe_drive_pending  # type: ignore[attr-defined]
