# -*- coding: utf-8 -*-
"""QMT / eltdx 整推行情订阅提供方（QuoteFeed，feed_qmt）。"""
from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Any, Callable, Iterable

from app.plugins.feed_qmt.helpers import (
    CONSUME_IDLE_TIMEOUT_S,
    INTEREST_INTERVAL_S,
    OFFSESSION_POLL_S,
    OFFSESSION_SUPERVISOR_S,
    QUEUE_MAXSIZE,
    SUPERVISOR_INTERVAL_S,
    _in_active_window,
    _in_session,
    apply_order_overlay,
    build_quote_view,
    parse_tick,
    to_ts_code_pure,
)

logger = logging.getLogger("panel_v2.plugin.feed_qmt.quote_feed")

_CTX: Any = None


def set_context(ctx: Any) -> None:
    global _CTX
    _CTX = ctx


def get_context() -> Any:
    return _CTX


class QuoteFeed:
    """整推/轮询行情：单例订阅 + 内存快照 + 队列派发。"""

    def __init__(
        self, host: str = "127.0.0.1", port: int = 58610, xtdata_module: Any = None,
        retry: int = 3, retry_interval_s: float = 30.0, stale_s: float = 60.0,
        reconnect_throttle_s: float = 60.0, dispatch_interval_s: float = 0.05,
        session_gate: bool | None = None, order_quote_fn: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        self._host, self._port, self._xt_module, self._order_quote_fn = host, int(port), xtdata_module, order_quote_fn
        self._session_gate = (xtdata_module is None) if session_gate is None else bool(session_gate)
        self._retry, self._retry_interval_s = max(1, int(retry)), float(retry_interval_s)
        self._stale_s, self._reconnect_throttle_s = float(stale_s), float(reconnect_throttle_s)
        self._dispatch_interval_s, self._patrol_s = float(dispatch_interval_s), SUPERVISOR_INTERVAL_S

        self._lock, self._listener_lock = threading.Lock(), threading.Lock()
        self._queue: queue.Queue = queue.Queue(maxsize=QUEUE_MAXSIZE)
        self._quotes: dict[str, dict[str, Any]] = {}
        self._codes: set[str] = set()
        self._subscribed: set[str] = set()
        self._listeners: list[Callable[[dict[str, dict]], None]] = []

        self._state = "DISABLED"
        self._connected = self._ever_connected = self._started = self._poll_started = False
        self._error: str | None = None
        self._reconnects = self._tick_count = self._dropped = self._listener_errors = self._interest_errors = 0
        self._last_tick_mono: float | None = None
        self._last_tick_at: str | None = None
        self._last_connect_mono = self._last_stale_mono = self._last_interest_mono = 0.0
        self._interest_fn: Callable[[], Iterable[str]] | None = None
        self._stop_evt: threading.Event | None = None
        self._threads: list[threading.Thread] = []
        self._poll_thread: threading.Thread | None = None

    def _trade_clock(self) -> Any:
        return _CTX.trade_clock if _CTX is not None else None

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started, self._stop_evt, self._state, self._error = True, threading.Event(), "CONNECTING", None
            evt = self._stop_evt
        self._threads = [
            threading.Thread(target=self._supervise_loop, args=(evt,), name="panel-v2-feed-supervisor", daemon=True),
            threading.Thread(target=self._consume_loop, args=(evt,), name="panel-v2-feed-dispatch", daemon=True),
        ]
        for th in self._threads:
            th.start()

    def stop(self) -> None:
        with self._lock:
            if not self._started:
                return
            self._started, evt = False, self._stop_evt
        if evt is not None:
            evt.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        self._disconnect_quiet()
        with self._lock:
            self._connected, self._subscribed, self._poll_started = False, set(), False
            poll_th, self._poll_thread = self._poll_thread, None
        cur = threading.current_thread()
        for th in [*self._threads, *([poll_th] if poll_th is not None else [])]:
            if th is not cur:
                try:
                    th.join(timeout=2.0)
                except Exception:  # noqa: BLE001
                    pass
        self._threads = []
        with self._lock:
            self._state = "STOPPED"

    def ensure(self, codes: Iterable[str]) -> None:
        items = [codes] if isinstance(codes, str) else (codes or ())
        with self._lock:
            for raw in items:
                if key := str(raw or "").strip():
                    self._codes.add(to_ts_code_pure(key) or key)

    def add_listener(self, fn: Callable[[dict[str, dict]], None]) -> None:
        if callable(fn):
            with self._listener_lock:
                if fn not in self._listeners:
                    self._listeners.append(fn)

    def set_interest_provider(self, fn: Callable[[], Iterable[str]] | None) -> None:
        with self._lock:
            self._interest_fn, self._last_interest_mono = (fn if callable(fn) else None), 0.0

    def _refresh_interest(self) -> None:
        with self._lock:
            fn = self._interest_fn
        if fn is None:
            return
        try:
            codes = fn()
            self.ensure([codes] if isinstance(codes, str) else (codes or ()))
        except Exception:  # noqa: BLE001
            with self._lock:
                self._interest_errors += 1

    def quote(self, code: str) -> dict | None:
        raw = str(code or "").strip()
        if not raw:
            return None
        keys = list(dict.fromkeys(c for c in (raw, to_ts_code_pure(raw), raw.upper(), raw.lower()) if c))
        with self._lock:
            tick = next((self._quotes[k] for k in keys if k in self._quotes), None)
        return None if tick is None else build_quote_view(tick, time.monotonic(), time.time())

    def snapshot(self, codes: Iterable[str]) -> dict[str, dict]:
        items = [codes] if isinstance(codes, str) else (codes or ())
        return {str(c): q for c in items if (q := self.quote(c)) is not None}

    def order_quote(self, ts_code: str) -> dict[str, Any]:
        try:
            if callable(self._order_quote_fn):
                base = self._order_quote_fn(ts_code)
            elif _CTX is not None:
                base = _CTX.quotes.order_quote(ts_code)
            else:
                from app.core.contract import get_hook  # noqa: PLC0415

                hook = get_hook("quotes.provider")
                prov = hook() if callable(hook) else None
                base = prov.order_quote(ts_code) if prov is not None else {}
        except Exception as exc:  # noqa: BLE001
            logger.warning("order_quote 取底稿失败: %s: %s", type(exc).__name__, exc)
            return {}
        return apply_order_overlay(base, self.quote(ts_code)) if isinstance(base, dict) and base else {}

    def status(self) -> dict[str, Any]:
        with self._lock:
            subs, codes, last_mono = sorted(self._subscribed), sorted(self._codes), self._last_tick_mono
            return {
                "state": self._state, "connected": bool(self._connected),
                "subscribed": subs, "subscribed_count": len(subs),
                "codes": codes, "codes_count": len(codes),
                "tick_count": self._tick_count, "last_tick_at": self._last_tick_at,
                "last_tick_age_s": None if last_mono is None else round(max(0.0, time.monotonic() - last_mono), 1),
                "reconnect_count": self._reconnects, "error": self._error,
                "queue_len": self._queue.qsize(), "dropped": self._dropped,
                "listener_errors": self._listener_errors, "interest_provider": self._interest_fn is not None,
                "interest_errors": self._interest_errors, "host": f"{self._host}:{self._port}",
                "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }

    def _parse_tick(self, code: str, payload: Any, now: float) -> dict[str, Any] | None:
        return parse_tick(code, payload, now, time.monotonic())

    def _on_quote(self, datas: Any) -> None:
        if (self._stop_evt is not None and self._stop_evt.is_set()) or not self._connected or not isinstance(datas, dict):
            return
        now = time.time()
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
        for raw_code, payload in datas.items():
            code = str(raw_code or "").strip()
            tick = self._parse_tick(code, payload, now) if code else None
            if tick is None:
                continue
            with self._lock:
                self._quotes[code], self._tick_count = tick, self._tick_count + 1
                self._last_tick_mono, self._last_tick_at = time.monotonic(), stamp
            try:
                self._queue.put_nowait(tick)
            except queue.Full:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self._queue.put_nowait(tick)
                except queue.Full:
                    pass
                with self._lock:
                    self._dropped += 1

    def _consume_loop(self, evt: threading.Event) -> None:
        while not evt.is_set():
            try:
                first = self._queue.get(timeout=CONSUME_IDLE_TIMEOUT_S)
            except queue.Empty:
                continue
            if first is None:
                if evt.is_set():
                    break
                continue
            try:
                self._drain_once(first=first)
            except Exception:  # noqa: BLE001
                logger.exception("QuoteFeed 派发异常")
            if self._dispatch_interval_s > 0:
                evt.wait(self._dispatch_interval_s)

    def _drain_once(self, first: dict[str, Any] | None = None) -> int:
        evt = self._stop_evt
        if evt is not None and evt.is_set():
            return 0
        batch: dict[str, dict[str, Any]] = {}
        if isinstance(first, dict):
            batch[str(first.get("code") or "")] = first
        while True:
            try:
                tick = self._queue.get_nowait()
            except queue.Empty:
                break
            batch[str(tick.get("code") or "")] = tick
        batch.pop("", None)
        if not batch:
            return 0
        with self._listener_lock:
            listeners = list(self._listeners)
        for fn in listeners:
            if evt is not None and evt.is_set():
                break
            try:
                fn(batch)
            except Exception:  # noqa: BLE001
                with self._lock:
                    self._listener_errors += 1
        return len(batch)

    def _enter_idle_off_session(self) -> None:
        with self._lock:
            was_connected = self._connected
        if was_connected:
            self._disconnect_quiet()
        with self._lock:
            self._connected, self._subscribed, self._state, self._error = False, set(), "IDLE", None

    def _supervise_loop(self, evt: threading.Event) -> None:
        self._connect_with_retry(evt)
        while not evt.is_set():
            if self._session_gate and not _in_active_window(trade_clock=self._trade_clock()):
                self._enter_idle_off_session()
                evt.wait(OFFSESSION_SUPERVISOR_S)
                continue
            try:
                self._pump_once()
            except Exception:  # noqa: BLE001
                logger.exception("QuoteFeed supervisor 异常")
            evt.wait(self._patrol_s)

    def _pump_once(self) -> bool:
        now = time.monotonic()
        if self._interest_fn is not None and (now - self._last_interest_mono) >= INTEREST_INTERVAL_S:
            self._last_interest_mono = now
            self._refresh_interest()
        with self._lock:
            connected, codes, subscribed, last_tick = self._connected, set(self._codes), set(self._subscribed), self._last_tick_mono
        if not connected:
            if now - self._last_connect_mono >= self._reconnect_throttle_s:
                self._connect_once()
            return self._connected
        if codes and codes != subscribed:
            self._subscribe_all()
        if subscribed and _in_session(trade_clock=self._trade_clock()):
            ref = last_tick if last_tick is not None else self._last_connect_mono
            if ref and (now - ref) > self._stale_s and (now - self._last_stale_mono) >= self._reconnect_throttle_s:
                self._last_stale_mono = now
                self._hard_reconnect()
        return self._connected

    def _xt(self) -> Any:
        if self._xt_module is not None:
            return self._xt_module
        try:
            if _CTX is not None:
                self._xt_module = _CTX.import_provider_sdk("xtquant.xtdata")
            else:
                import xtquant.xtdata as _mod  # noqa: PLC0415

                self._xt_module = _mod
            return self._xt_module
        except Exception as exc:  # noqa: BLE001
            self._set_error(f"行情 SDK 不可用: {type(exc).__name__}: {exc}")
            return None

    def _set_error(self, text: str) -> None:
        with self._lock:
            self._error, self._state = text, "ERROR"

    def _connect_with_retry(self, evt: threading.Event) -> bool:
        if self._session_gate and not _in_active_window(trade_clock=self._trade_clock()):
            self._enter_idle_off_session()
            return False
        for attempt in range(1, self._retry + 1):
            if evt.is_set():
                return False
            if self._connect_once():
                return True
            if attempt < self._retry:
                evt.wait(self._retry_interval_s)
        return False

    def _connect_once(self) -> bool:
        with self._lock:
            self._state = "CONNECTING"
        self._last_connect_mono = time.monotonic()
        if (xt := self._xt()) is None:
            return False
        try:
            probe = getattr(xt, "qmt_port_open", None)
            if not (probe() if callable(probe) else xt.connect()):
                raise RuntimeError("行情源不可达")
        except Exception as exc:  # noqa: BLE001
            self._set_error(f"探活失败: {type(exc).__name__}: {exc}")
            return False
        with self._lock:
            self._connected, self._error, self._state = True, None, "CONNECTED"
            self._reconnects += int(self._ever_connected)
            self._ever_connected = True
            need_start, self._poll_started, stop_evt = not self._poll_started, True, self._stop_evt
        self._subscribe_all()
        if need_start:
            poll_th = threading.Thread(target=self._poll_loop, args=(stop_evt,), daemon=True, name="quote-feed-poll")
            with self._lock:
                self._poll_thread = poll_th
            poll_th.start()
        return True

    def _subscribe_all(self) -> bool:
        with self._lock:
            if new_codes := self._codes - self._subscribed:
                self._subscribed |= new_codes
                self._error = None
                if self._connected:
                    self._state = "CONNECTED"
        return True

    def _poll_once(self) -> bool:
        with self._lock:
            codes = sorted(self._subscribed)
        xt = self._xt() if codes else None
        if not (datas := (xt.get_full_tick(codes) if xt is not None else None)):
            return False
        self._on_quote(datas)
        return True

    def _poll_loop(self, evt: threading.Event | None = None) -> None:
        while True:
            cur_evt = evt or self._stop_evt
            if cur_evt is not None and cur_evt.is_set():
                break
            with self._lock:
                has_subs = bool(self._subscribed)
            if has_subs and _in_session(trade_clock=self._trade_clock()):
                try:
                    self._poll_once()
                except Exception as exc:  # noqa: BLE001
                    self._set_error(f"行情轮询: {type(exc).__name__}: {exc}")
                wait_s = 1.0
            else:
                wait_s = OFFSESSION_POLL_S if self._session_gate else 5.0
            if cur_evt is not None:
                cur_evt.wait(wait_s)
                if cur_evt.is_set():
                    break
            else:
                time.sleep(wait_s)

    def _disconnect_quiet(self) -> None:
        xt = self._xt()
        if callable(fn := getattr(xt, "disconnect", None) if xt is not None else None):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass

    def _hard_reconnect(self) -> bool:
        self._disconnect_quiet()
        with self._lock:
            self._connected, self._subscribed = False, set()
        return self._connect_once()


_FEED_LOCK = threading.Lock()
_FEED: QuoteFeed | None = None


def get_feed() -> QuoteFeed:
    global _FEED
    with _FEED_LOCK:
        if _FEED is None:
            _FEED = QuoteFeed()
        return _FEED


def start_feed() -> QuoteFeed:
    f = get_feed()
    f.start()
    return f


def _stop_quiet(feed: QuoteFeed | None) -> None:
    if feed is not None:
        try:
            feed.stop()
        except Exception:  # noqa: BLE001
            pass


def stop_feed() -> None:
    with _FEED_LOCK:
        f = _FEED
    _stop_quiet(f)


def reset_feed() -> None:
    global _FEED
    with _FEED_LOCK:
        feed, _FEED = _FEED, None
    _stop_quiet(feed)
