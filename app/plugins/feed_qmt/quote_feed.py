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
    code_keys,
    collect_new_codes,
    compute_new_subscriptions,
    dispatch_listeners,
    drain_batch,
    enqueue_latest,
    format_status,
    join_threads,
    parse_tick,
    probe_xt_ready,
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
        self,
        host: str = "127.0.0.1",
        port: int = 58610,
        xtdata_module: Any = None,
        retry: int = 3,
        retry_interval_s: float = 30.0,
        stale_s: float = 60.0,
        reconnect_throttle_s: float = 60.0,
        dispatch_interval_s: float = 0.05,
        session_gate: bool | None = None,
        order_quote_fn: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        self._host = host
        self._port = int(port)
        self._xt_module = xtdata_module
        self._order_quote_fn = order_quote_fn
        self._session_gate = (xtdata_module is None) if session_gate is None else bool(session_gate)
        self._retry = max(1, int(retry))
        self._retry_interval_s = float(retry_interval_s)
        self._stale_s = float(stale_s)
        self._reconnect_throttle_s = float(reconnect_throttle_s)
        self._dispatch_interval_s = float(dispatch_interval_s)
        self._patrol_s = SUPERVISOR_INTERVAL_S

        self._lock = threading.Lock()
        self._listener_lock = threading.Lock()
        self._queue: queue.Queue = queue.Queue(maxsize=QUEUE_MAXSIZE)

        self._quotes: dict[str, dict[str, Any]] = {}
        self._codes: set[str] = set()
        self._subscribed: set[str] = set()
        self._listeners: list[Callable[[dict[str, dict]], None]] = []

        self._state = "DISABLED"
        self._connected = False
        self._seq = 0
        self._seqs: list[int] = []
        self._error: str | None = None
        self._ever_connected = False
        self._reconnects = 0
        self._tick_count = 0
        self._dropped = 0
        self._listener_errors = 0
        self._last_tick_mono: float | None = None
        self._last_tick_at: str | None = None
        self._last_connect_mono = 0.0
        self._last_stale_mono = 0.0
        self._interest_fn: Callable[[], Iterable[str]] | None = None
        self._last_interest_mono = 0.0
        self._interest_errors = 0

        self._started = False
        self._stop_evt: threading.Event | None = None
        self._threads: list[threading.Thread] = []
        self._poll_started = False
        self._poll_thread: threading.Thread | None = None

    def _trade_clock(self) -> Any:
        return _CTX.trade_clock if _CTX is not None else None

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop_evt = threading.Event()
            self._state = "CONNECTING"
            self._error = None
        evt = self._stop_evt
        sup = threading.Thread(target=self._supervise_loop, args=(evt,), name="panel-v2-feed-supervisor", daemon=True)
        con = threading.Thread(target=self._consume_loop, args=(evt,), name="panel-v2-feed-dispatch", daemon=True)
        self._threads = [sup, con]
        sup.start()
        con.start()
        logger.info("QuoteFeed 启动（%s:%s）", self._host, self._port)

    def stop(self) -> None:
        with self._lock:
            if not self._started:
                return
            self._started = False
            evt = self._stop_evt
        if evt is not None:
            evt.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        self._unsubscribe_quiet()
        self._disconnect_quiet()
        with self._lock:
            self._connected = False
            self._subscribed = set()
            self._seq = 0
            self._seqs = []
            self._poll_started = False
            poll_th = self._poll_thread
            self._poll_thread = None
        threads_to_join = list(self._threads)
        if poll_th is not None:
            threads_to_join.append(poll_th)
        join_threads(threads_to_join, threading.current_thread())
        self._threads = []
        with self._lock:
            self._state = "STOPPED"
        logger.info("QuoteFeed 已停止")

    def ensure(self, codes: Iterable[str]) -> None:
        with self._lock:
            add = collect_new_codes(codes, self._codes, to_ts_code_pure)
        if add:
            logger.debug("QuoteFeed 登记待订阅: %s", sorted(add))

    def add_listener(self, fn: Callable[[dict[str, dict]], None]) -> None:
        if not callable(fn):
            return
        with self._listener_lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def set_interest_provider(self, fn: Callable[[], Iterable[str]] | None) -> None:
        with self._lock:
            self._interest_fn = fn if callable(fn) else None
            self._last_interest_mono = 0.0

    def _refresh_interest(self) -> None:
        with self._lock:
            fn = self._interest_fn
        if fn is None:
            return
        try:
            codes = fn()
        except Exception:  # noqa: BLE001
            with self._lock:
                self._interest_errors += 1
            logger.warning("QuoteFeed interest provider 异常（已计数，不中断）", exc_info=True)
            return
        if isinstance(codes, str):
            codes = [codes]
        try:
            self.ensure(codes or ())
        except Exception:  # noqa: BLE001
            with self._lock:
                self._interest_errors += 1
            logger.warning("QuoteFeed interest ensure 异常（已计数，不中断）", exc_info=True)

    def _keys(self, code: str) -> list[str]:
        return code_keys(code, to_ts_code_pure)

    def quote(self, code: str) -> dict | None:
        tick = None
        with self._lock:
            for key in self._keys(code):
                hit = self._quotes.get(key)
                if hit is not None:
                    tick = hit
                    break
        if tick is None:
            return None
        return build_quote_view(tick, time.monotonic(), time.time())

    def snapshot(self, codes: Iterable[str]) -> dict[str, dict]:
        if isinstance(codes, str):
            codes = [codes]
        out: dict[str, dict] = {}
        for code in codes or ():
            q = self.quote(code)
            if q is not None:
                out[str(code)] = q
        return out

    def _fetch_base_order_quote(self, ts_code: str) -> dict[str, Any]:
        if callable(self._order_quote_fn):
            return self._order_quote_fn(ts_code)
        if _CTX is not None:
            return _CTX.quotes.order_quote(ts_code)
        from app.core.contract import get_hook  # noqa: PLC0415

        hook = get_hook("quotes.provider")
        if callable(hook):
            prov = hook()
            if prov is not None:
                return prov.order_quote(ts_code)
        return {}

    def order_quote(self, ts_code: str) -> dict[str, Any]:
        try:
            base = self._fetch_base_order_quote(ts_code)
        except Exception as exc:  # noqa: BLE001
            logger.warning("order_quote 取底稿失败: %s: %s", type(exc).__name__, exc)
            return {}
        if not isinstance(base, dict) or not base:
            return {}
        qm = self.quote(ts_code)
        return apply_order_overlay(base, qm)

    def status(self) -> dict[str, Any]:
        with self._lock:
            snap = dict(
                state=self._state, connected=bool(self._connected),
                subs=sorted(self._subscribed), codes=sorted(self._codes),
                tick_count=self._tick_count, last_mono=self._last_tick_mono,
                last_str=self._last_tick_at, recon=self._reconnects,
                err=self._error, dropped=self._dropped,
                listener_errors=self._listener_errors,
                interest_errors=self._interest_errors,
                has_interest=self._interest_fn is not None,
            )
        return format_status(
            **snap, queue_len=self._queue.qsize(), host=self._host, port=self._port,
            now_mono=time.monotonic(),
        )

    def _on_quote(self, datas: Any) -> None:
        evt = self._stop_evt
        if evt is not None and evt.is_set():
            return
        if not self._connected or not isinstance(datas, dict):
            return
        now = time.time()
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
        for raw_code, payload in datas.items():
            code = str(raw_code or "").strip()
            if not code:
                continue
            tick = self._parse_tick(code, payload, now)
            if tick is None:
                continue
            with self._lock:
                self._quotes[code] = tick
                self._tick_count += 1
                self._last_tick_mono = time.monotonic()
                self._last_tick_at = stamp
            self._push(tick)

    def _parse_tick(self, code: str, payload: Any, now: float) -> dict[str, Any] | None:
        return parse_tick(code, payload, now, time.monotonic())

    def _push(self, tick: dict[str, Any]) -> None:
        if enqueue_latest(self._queue, tick):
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
        batch = drain_batch(self._queue, first)
        if not batch:
            return 0
        with self._listener_lock:
            listeners = list(self._listeners)

        def _on_err() -> None:
            with self._lock:
                self._listener_errors += 1
            logger.warning("QuoteFeed listener 异常（已计数，不中断）", exc_info=True)

        dispatch_listeners(listeners, evt, batch, _on_err)
        return len(batch)

    def _enter_idle_off_session(self) -> None:
        with self._lock:
            was_connected = self._connected
        if was_connected:
            self._unsubscribe_quiet()
            self._disconnect_quiet()
        with self._lock:
            self._connected = False
            self._subscribed = set()
            self._state = "IDLE"
            self._error = None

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
            connected = self._connected
            codes = set(self._codes)
            subscribed = set(self._subscribed)
            last_tick = self._last_tick_mono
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
                logger.warning("QuoteFeed 交易时段 %.0fs 无 tick，重连", now - ref)
                self._hard_reconnect()
        return self._connected

    def _xt(self) -> Any:
        """取行情模块（通过 ctx.import_provider_sdk 受控导入，零 sys.path 改动）。"""
        if self._xt_module is not None:
            return self._xt_module
        if _CTX is not None:
            try:
                mod = _CTX.import_provider_sdk("xtquant.xtdata")
                self._xt_module = mod
                return mod
            except Exception as exc:  # noqa: BLE001
                self._set_error(f"行情 SDK 不可用: {type(exc).__name__}: {exc}")
                return None
        try:
            import xtquant.xtdata as _xtdata  # noqa: PLC0415

            self._xt_module = _xtdata
            return _xtdata
        except Exception as exc:  # noqa: BLE001
            self._set_error(f"行情 SDK 不可用: {type(exc).__name__}: {exc}")
            return None

    def _set_error(self, text: str) -> None:
        with self._lock:
            self._error = text
            self._state = "ERROR"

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
        logger.warning("QuoteFeed 启动连接失败（%d 次），转入每 %.0fs 重连", self._retry, self._reconnect_throttle_s)
        return False

    def _connect_once(self) -> bool:
        with self._lock:
            self._state = "CONNECTING"
        self._last_connect_mono = time.monotonic()
        xt = self._xt()
        if xt is None:
            return False
        try:
            probe_xt_ready(xt)
        except Exception as exc:  # noqa: BLE001
            self._set_error(f"探活失败: {type(exc).__name__}: {exc}")
            return False
        with self._lock:
            self._connected = True
            self._error = None
            self._state = "CONNECTED"
            if self._ever_connected:
                self._reconnects += 1
            self._ever_connected = True
            need_start = not self._poll_started
            self._poll_started = True
            stop_evt = self._stop_evt
        self._subscribe_all()
        if need_start:
            poll_th = threading.Thread(target=self._poll_loop, args=(stop_evt,), daemon=True, name="quote-feed-poll")
            with self._lock:
                self._poll_thread = poll_th
            poll_th.start()
        return True

    def _subscribe_all(self) -> bool:
        with self._lock:
            new_codes = compute_new_subscriptions(self._codes, self._subscribed)
        if not new_codes:
            return True
        with self._lock:
            self._subscribed |= set(new_codes)
            self._error = None
            if self._connected:
                self._state = "CONNECTED"
        logger.info("QuoteFeed 登记 %d 只（累计 %d）", len(new_codes), len(self._subscribed))
        return True

    def _poll_once(self) -> bool:
        with self._lock:
            codes = sorted(self._subscribed)
        if not codes:
            return False
        xt = self._xt()
        if xt is None:
            return False
        datas = xt.get_full_tick(codes)
        if not datas:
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

    def _unsubscribe_quiet(self) -> None:
        with self._lock:
            self._seqs = []
            self._seq = 0

    def _disconnect_quiet(self) -> None:
        xt = self._xt()
        fn = getattr(xt, "disconnect", None) if xt is not None else None
        if not callable(fn):
            return
        try:
            fn()
        except Exception:  # noqa: BLE001
            pass

    def _hard_reconnect(self) -> bool:
        self._unsubscribe_quiet()
        self._disconnect_quiet()
        with self._lock:
            self._connected = False
            self._subscribed = set()
            self._seq = 0
            self._seqs = []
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


def stop_feed() -> None:
    with _FEED_LOCK:
        f = _FEED
    if f is not None:
        try:
            f.stop()
        except Exception:  # noqa: BLE001
            pass


def reset_feed() -> None:
    global _FEED
    with _FEED_LOCK:
        feed = _FEED
        _FEED = None
    if feed is not None:
        try:
            feed.stop()
        except Exception:  # noqa: BLE001
            pass
