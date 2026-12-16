# -*- coding: utf-8 -*-
"""QMT / eltdx 整推行情订阅提供方（QuoteFeed，feed_qmt）。"""
from __future__ import annotations

from contextlib import suppress
import logging, queue, threading, time
from typing import Any, Callable, Iterable

from app.plugins.feed_qmt import helpers as H

logger = logging.getLogger("panel_v2.plugin.feed_qmt.quote_feed")
OFFSESSION_POLL_S = H.OFFSESSION_POLL_S
_in_session, _in_active_window = H._in_session, H._in_active_window
_CTX: Any = None
_FEED_LOCK = threading.Lock()
_FEED: "QuoteFeed | None" = None

def set_context(ctx: Any) -> None:
    global _CTX
    _CTX = ctx

get_context = lambda: _CTX  # noqa: E731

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
        self._dispatch_interval_s, self._patrol_s = float(dispatch_interval_s), H.SUPERVISOR_INTERVAL_S
        self._lock, self._listener_lock = threading.Lock(), threading.Lock()
        self._queue: queue.Queue = queue.Queue(maxsize=H.QUEUE_MAXSIZE)
        self._quotes, self._codes, self._subscribed, self._listeners, self._threads = {}, set(), set(), [], []
        self._state, self._error = "DISABLED", None
        self._connected = self._ever_connected = self._started = self._poll_started = False
        self._reconnects = self._tick_count = self._dropped = self._listener_errors = self._interest_errors = 0
        self._last_connect_mono = self._last_stale_mono = self._last_interest_mono = 0.0
        self._last_tick_mono = self._last_tick_at = self._interest_fn = self._stop_evt = self._poll_thread = None

    def _tc(self) -> Any:
        return _CTX.trade_clock if _CTX is not None else None

    def _set_error(self, text: str) -> None:
        with self._lock:
            self._error, self._state = text, "ERROR"

    def _spawn(self, target: Callable[..., None], name: str, *args: Any) -> threading.Thread:
        th = threading.Thread(target=target, args=args, name=name, daemon=True)
        th.start()
        return th

    def _reset_conn(self, state: str | None = None) -> None:
        with self._lock:
            was = self._connected
        if was and (xt := self._xt()) is not None and callable(fn := getattr(xt, "disconnect", None)):
            with suppress(Exception):
                fn()
        with self._lock:
            self._connected, self._subscribed = False, set()
            if state is not None:
                self._state, self._error = state, None

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            evt = self._stop_evt = threading.Event()
            self._started, self._state, self._error = True, "CONNECTING", None
        self._threads = [
            self._spawn(self._supervise_loop, "panel-v2-feed-supervisor", evt),
            self._spawn(self._consume_loop, "panel-v2-feed-dispatch", evt),
        ]

    def stop(self) -> None:
        with self._lock:
            if not self._started:
                return
            self._started, evt, self._poll_started = False, self._stop_evt, False
            poll_th, self._poll_thread = self._poll_thread, None
        if evt is not None:
            evt.set()
        with suppress(queue.Full):
            self._queue.put_nowait(None)
        self._reset_conn("STOPPED")
        cur = threading.current_thread()
        for th in (*self._threads, poll_th):
            if th is not None and th is not cur:
                with suppress(Exception):
                    th.join(timeout=2.0)
        self._threads = []

    def ensure(self, codes: Iterable[str]) -> None:
        with self._lock:
            self._codes.update(H.to_ts_code_pure(k) or k for raw in ([codes] if isinstance(codes, str) else (codes or ())) if (k := str(raw or "").strip()))

    def add_listener(self, fn: Callable[[dict[str, dict]], None]) -> None:
        if callable(fn):
            with self._listener_lock:
                if fn not in self._listeners:
                    self._listeners.append(fn)

    def set_interest_provider(self, fn: Callable[[], Iterable[str]] | None) -> None:
        with self._lock:
            self._interest_fn, self._last_interest_mono = (fn if callable(fn) else None), 0.0

    def quote(self, code: str) -> dict | None:
        if not (raw := str(code or "").strip()):
            return None
        keys = dict.fromkeys(c for c in (raw, H.to_ts_code_pure(raw), raw.upper(), raw.lower()) if c)
        with self._lock:
            tick = next((self._quotes[k] for k in keys if k in self._quotes), None)
        return None if tick is None else H.build_quote_view(tick, time.monotonic(), time.time())

    def snapshot(self, codes: Iterable[str]) -> dict[str, dict]:
        return {str(c): q for c in ([codes] if isinstance(codes, str) else (codes or ())) if (q := self.quote(c)) is not None}

    def order_quote(self, ts_code: str) -> dict[str, Any]:
        try:
            if callable(self._order_quote_fn):
                base = self._order_quote_fn(ts_code)
            elif _CTX is not None:
                base = _CTX.quotes.order_quote(ts_code)
            else:
                from app.core.contract import get_hook  # noqa: PLC0415
                prov = hook() if callable(hook := get_hook("quotes.provider")) else None
                base = prov.order_quote(ts_code) if prov is not None else {}
        except Exception as exc:  # noqa: BLE001
            logger.warning("order_quote 取底稿失败: %s: %s", type(exc).__name__, exc)
            return {}
        return H.apply_order_overlay(base, self.quote(ts_code)) if isinstance(base, dict) and base else {}

    def status(self) -> dict[str, Any]:
        with self._lock:
            subs, codes, lm = sorted(self._subscribed), sorted(self._codes), self._last_tick_mono
            return {
                "state": self._state, "connected": bool(self._connected), "subscribed": subs, "subscribed_count": len(subs),
                "codes": codes, "codes_count": len(codes), "tick_count": self._tick_count, "last_tick_at": self._last_tick_at,
                "last_tick_age_s": None if lm is None else round(max(0.0, time.monotonic() - lm), 1),
                "reconnect_count": self._reconnects, "error": self._error, "queue_len": self._queue.qsize(), "dropped": self._dropped,
                "listener_errors": self._listener_errors, "interest_provider": self._interest_fn is not None,
                "interest_errors": self._interest_errors, "host": f"{self._host}:{self._port}", "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }

    def _on_quote(self, datas: Any) -> None:
        if (self._stop_evt and self._stop_evt.is_set()) or not self._connected or not isinstance(datas, dict):
            return
        now, stamp = time.time(), time.strftime("%Y-%m-%d %H:%M:%S")
        for raw_code, payload in datas.items():
            if not (code := str(raw_code or "").strip()) or (tick := H.parse_tick(code, payload, now, time.monotonic())) is None:
                continue
            with self._lock:
                self._quotes[code], self._tick_count = tick, self._tick_count + 1
                self._last_tick_mono, self._last_tick_at = time.monotonic(), stamp
            if self._queue.full():
                with suppress(queue.Empty):
                    self._queue.get_nowait()
                with self._lock:
                    self._dropped += 1
            with suppress(queue.Full):
                self._queue.put_nowait(tick)

    def _parse_tick(self, code: str, payload: Any, now: float | None = None, mono_now: float | None = None) -> dict[str, Any] | None:
        return H.parse_tick(code, payload, time.time() if now is None else now, time.monotonic() if mono_now is None else mono_now)

    def _consume_loop(self, evt: threading.Event) -> None:
        while not evt.is_set():
            with suppress(queue.Empty):
                if (first := self._queue.get(timeout=H.CONSUME_IDLE_TIMEOUT_S)) is not None:
                    try:
                        self._drain_once(first=first)
                    except Exception:  # noqa: BLE001
                        logger.exception("QuoteFeed 派发异常")
                    if self._dispatch_interval_s > 0:
                        evt.wait(self._dispatch_interval_s)

    def _drain_once(self, first: dict[str, Any] | None = None) -> int:
        if (evt := self._stop_evt) is not None and evt.is_set():
            return 0
        batch: dict[str, dict[str, Any]] = {str(first.get("code") or ""): first} if isinstance(first, dict) else {}
        with suppress(queue.Empty):
            while True:
                if isinstance(tick := self._queue.get_nowait(), dict):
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

    def _supervise_loop(self, evt: threading.Event) -> None:
        self._connect_with_retry(evt)
        while not evt.is_set():
            if self._session_gate and not _in_active_window(trade_clock=self._tc()):
                self._reset_conn("IDLE")
                evt.wait(H.OFFSESSION_SUPERVISOR_S)
                continue
            try:
                self._pump_once()
            except Exception:  # noqa: BLE001
                logger.exception("QuoteFeed supervisor 异常")
            evt.wait(self._patrol_s)

    def _pump_once(self) -> bool:
        now = time.monotonic()
        if (fn := self._interest_fn) is not None and (now - self._last_interest_mono) >= H.INTEREST_INTERVAL_S:
            self._last_interest_mono = now
            try:
                self.ensure(fn())
            except Exception:  # noqa: BLE001
                with self._lock:
                    self._interest_errors += 1
        with self._lock:
            connected, codes, subs, last_tick = self._connected, set(self._codes), set(self._subscribed), self._last_tick_mono
        if not connected:
            if now - self._last_connect_mono >= self._reconnect_throttle_s:
                self._connect_once()
            return self._connected
        if codes and codes != subs:
            with self._lock:
                self._subscribed, self._error = self._subscribed | self._codes, None
        if subs and _in_session(trade_clock=self._tc()):
            ref = last_tick if last_tick is not None else self._last_connect_mono
            if ref and (now - ref) > self._stale_s and (now - self._last_stale_mono) >= self._reconnect_throttle_s:
                self._last_stale_mono = now
                self._reset_conn()
                self._connect_once()
        return self._connected

    def _xt(self) -> Any:
        if self._xt_module is None:
            try:
                self._xt_module = _CTX.import_provider_sdk("xtquant.xtdata") if _CTX is not None else __import__("xtquant.xtdata", fromlist=["xtdata"])
            except Exception as exc:  # noqa: BLE001
                self._set_error(f"行情 SDK 不可用: {type(exc).__name__}: {exc}")
        return self._xt_module

    def _connect_with_retry(self, evt: threading.Event) -> bool:
        if self._session_gate and not _in_active_window(trade_clock=self._tc()):
            self._reset_conn("IDLE")
            return False
        for attempt in range(1, self._retry + 1):
            if evt.is_set() or self._connect_once():
                return not evt.is_set()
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
            self._subscribed |= self._codes
            self._reconnects, self._ever_connected = self._reconnects + int(self._ever_connected), True
            need_start, self._poll_started, stop_evt = not self._poll_started, True, self._stop_evt
            if need_start:
                self._poll_thread = self._spawn(self._poll_loop, "quote-feed-poll", stop_evt)
        return True

    def _poll_once(self) -> bool:
        with self._lock:
            codes = sorted(self._subscribed)
        if not codes or (xt := self._xt()) is None or not (datas := xt.get_full_tick(codes)):
            return False
        self._on_quote(datas)
        return True

    def _poll_loop(self, evt: threading.Event | None = None) -> None:
        while not ((cur := evt or self._stop_evt) and cur.is_set()):
            with self._lock:
                has_subs = bool(self._subscribed)
            wait_s = OFFSESSION_POLL_S if self._session_gate else 5.0
            if has_subs and _in_session(trade_clock=self._tc()):
                try:
                    self._poll_once()
                except Exception as exc:  # noqa: BLE001
                    self._set_error(f"行情轮询: {type(exc).__name__}: {exc}")
                wait_s = 1.0
            if cur.wait(wait_s) if cur is not None else time.sleep(wait_s):
                break

def get_feed() -> QuoteFeed:
    global _FEED
    with _FEED_LOCK:
        _FEED = _FEED or QuoteFeed()
        return _FEED

def start_feed() -> QuoteFeed:
    (f := get_feed()).start()
    return f

def _stop_global(*, clear: bool = False) -> None:
    global _FEED
    with _FEED_LOCK:
        feed, _FEED = _FEED, (None if clear else _FEED)
    if feed is not None:
        with suppress(Exception):
            feed.stop()

stop_feed = lambda: _stop_global(clear=False)  # noqa: E731
reset_feed = lambda: _stop_global(clear=True)  # noqa: E731
