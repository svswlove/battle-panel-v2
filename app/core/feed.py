"""core 唯一的 QMT 行情订阅（4.1.3a-2 新增）。

**为什么要有这一层**：分时/五档/逐笔走 eltdx 按需 socket（`app.core.quotes`），
但「下单用行情快照」要拿到秒级的盘口更新，只能让 QMT 整推（`subscribe_whole_quote`）。
如果每个插件各自 `import xtquant`，就是 **N 个连接、N 套重连、N 份线程**——行情源一变改 N 处。
所以：全进程一个 `QuoteFeed` 单例，插件只能通过 `ctx.feed` 用（`manifest.data.feed: true`）。

**本文件是 core 里唯一允许出现 `xtquant` / `xtdata` 的文件**（契约 §4.1 的
`find_forbidden_quote_usage()` 静态扫描拦插件，feed 属 core 不受限）。
生产路径**延迟 import**；测试通过 `xtdata_module=` 注入假模块，**绝不真连 58610**。

**线程模型（3 个）**：
1. QMT 回调线程（`xtdata` 自己的线程）→ `_on_quote()`：只解析 + 写内存 + 入队；
   **绝不阻塞、绝不调 listener**（QMT 回调被卡住会拖死整个行情端）。
2. supervisor 线程（daemon）→ `_supervise_loop()`：连接/重连、`ensure()` 的新代码补订阅、
   交易时段 60s 无 tick 判流重连。**启动重试耗尽后仍每 60s 继续试**（QMT 可能晚于 8810 启动）。
3. consumer 线程（daemon）→ `_consume_loop()`：按 `dispatch_interval_s` drain 队列，
   同 code 只留最后一条，组成 batch 派发给 listener；listener 异常吞掉并计数。

**边界**：不写文件、不写库、不下单。行情只读，`order_quote()` 只做
「eltdx 打底 + 5 秒内 QMT 盘口覆盖」，`src` 标 `qmt` / `eltdx`。
"""

from __future__ import annotations

import logging
import queue
import sys
import threading
import time
from datetime import datetime, time as _dtime
from typing import Any, Callable, Iterable

from app.core import paths, quotes

logger = logging.getLogger("panel_v2.core.feed")

from app.core.feed_helpers import (  # noqa: F401 - re-export
    CONSUME_IDLE_TIMEOUT_S,
    FRESH_WINDOW_S,
    INTEREST_INTERVAL_S,
    MAX_LEVELS,
    OFFSESSION_POLL_S,
    OFFSESSION_SUPERVISOR_S,
    OVERLAY_WINDOW_S,
    QUEUE_MAXSIZE,
    SUPERVISOR_INTERVAL_S,
    TICK_MAX_AGE_S,
    _fmt_tick_time,
    _fresh_from_time,
    _in_active_window,
    _in_session,
    _int,
    _levels,
    _num,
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
)

# ---------------------------------------------------------------- QuoteFeed


class QuoteFeed:
    """QMT 整推行情：单例订阅 + 内存快照 + 队列派发。"""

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
    ) -> None:
        self._host = host
        self._port = int(port)
        # 测试注入的假模块；None 时生产路径延迟 import xtquant.xtdata
        self._xt_module = xtdata_module
        # 生产路径（未注入假模块）默认开启盘外休眠闸；单测注入假模块默认关闭以保持确定性
        self._session_gate = (xtdata_module is None) if session_gate is None else bool(session_gate)
        self._retry = max(1, int(retry))       # 启动阶段最多尝试次数（0 也至少试 1 次）
        self._retry_interval_s = float(retry_interval_s)
        self._stale_s = float(stale_s)
        self._reconnect_throttle_s = float(reconnect_throttle_s)
        self._dispatch_interval_s = float(dispatch_interval_s)
        # supervisor 巡检间隔（任务书要求 ≤1s 补订阅；测试可调小加速）
        self._patrol_s = SUPERVISOR_INTERVAL_S

        self._lock = threading.Lock()          # 保护 _quotes / _codes / _subscribed / 计数
        self._listener_lock = threading.Lock()
        self._queue: queue.Queue = queue.Queue(maxsize=QUEUE_MAXSIZE)

        self._quotes: dict[str, dict[str, Any]] = {}   # code → tick（内存快照，唯一权威）
        self._codes: set[str] = set()                  # 已登记（ensure）的标的
        self._subscribed: set[str] = set()             # 已成功订阅的标的
        self._listeners: list[Callable[[dict[str, dict]], None]] = []

        self._state = "DISABLED"      # DISABLED|CONNECTING|CONNECTED|ERROR|STOPPED
        self._connected = False
        self._seq = 0                 # 最近一次 subscribe_whole_quote 返回的订阅号（兼容/展示）
        self._seqs: list[int] = []    # 全部活跃订阅号（增量订阅会有多个，退订必须逐个退）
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
        # 4.1.3b：订阅清单提供方（`fn() -> Iterable[str]`）与上次取清单的时刻。
        # supervisor 每 INTEREST_INTERVAL_S 秒取一次，取到就 `ensure()`（**只增不减**）。
        self._interest_fn: Callable[[], Iterable[str]] | None = None
        self._last_interest_mono = 0.0
        self._interest_errors = 0

        self._started = False
        self._stop_evt: threading.Event | None = None
        self._threads: list[threading.Thread] = []
        # 2026-10-26：行情轮询线程（替代原 QMT 推送订阅），只用启一次
        self._poll_started = False
        self._poll_thread: threading.Thread | None = None

    # ------------------------------------------------------------ 生命周期

    def start(self) -> None:
        """启动 supervisor + consumer 两个 daemon 线程；**幂等**，可被 create_app 多次调用。

        连接本身在 supervisor 里做，所以 start() 立即返回：
        即使 QMT 没起（启动重试 3×30s），8810 也不会被阻塞。
        """
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop_evt = threading.Event()
            self._state = "CONNECTING"
            self._error = None
        evt = self._stop_evt
        sup = threading.Thread(target=self._supervise_loop, args=(evt,),
                               name="panel-v2-feed-supervisor", daemon=True)
        con = threading.Thread(target=self._consume_loop, args=(evt,),
                               name="panel-v2-feed-dispatch", daemon=True)
        self._threads = [sup, con]
        sup.start()
        con.start()
        logger.info("QuoteFeed 启动（QMT %s:%s）", self._host, self._port)

    def stop(self) -> None:
        """停止：set stop event → unsubscribe → disconnect → 等线程退出。**幂等**。

        停机路径**不允许抛**：shutdown 时抛异常会把整个进程退出码搞脏。
        停止后 QMT 回调即使还在路上也不会再进 listener（`_on_quote` / `_drain_once` 双保险）。
        """
        with self._lock:
            if not self._started:
                return                  # 从未启动 → 保持 DISABLED，幂等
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
        # 等线程退出（含 poll 线程）
        threads_to_join = list(self._threads)
        if poll_th is not None:
            threads_to_join.append(poll_th)
        join_threads(threads_to_join, threading.current_thread())
        self._threads = []
        with self._lock:
            self._state = "STOPPED"
        logger.info("QuoteFeed 已停止")

    # ------------------------------------------------------------ 订阅登记

    def ensure(self, codes: Iterable[str]) -> None:
        """增量登记订阅标的（**只增不减**）；新代码由 supervisor ≤1s 内补订阅。

        入参统一成 QMT 口径 `600519.SH`（`sh600519` 也能接受，这里归一）；
        无法归一的原样登记——订阅失败会在 status.error 里暴露，**不静默丢**。
        """
        with self._lock:
            add = collect_new_codes(codes, self._codes, quotes.to_ts_code)
        if add:
            logger.debug("QuoteFeed 登记待订阅: %s", sorted(add))

    def add_listener(self, fn: Callable[[dict[str, dict]], None]) -> None:
        """注册派发回调 `fn(batch)`，batch = {code: tick}（同 code 已是最后一条）。"""
        if not callable(fn):
            return
        with self._listener_lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def set_interest_provider(self, fn: Callable[[], Iterable[str]] | None) -> None:
        """注入「该订阅哪些代码」的提供方（4.1.3b）：`fn() -> Iterable[str]`。

        supervisor 每 `INTEREST_INTERVAL_S`（15s）调一次，把返回值交给 `ensure()`
        （**只增不减**，见 `ensure` 注释）。接上之后，持仓/条件单/挂单发生变化，
        新增标的会在 15 秒内被增量订阅，不需要重启进程。

        **异常一律吞掉**：订阅清单来自纸面账本，账本读失败/业务异常都不允许把
        supervisor 线程打死——行情订阅停了比少订阅几只票严重得多（错误只计数，
        在 `status()['interest_errors']` 里可见）。`fn=None` 表示撤掉提供方。
        """
        with self._lock:
            self._interest_fn = fn if callable(fn) else None
            # 立刻允许本轮取一次清单（否则注入后要先等满 15s 才开始订阅）
            self._last_interest_mono = 0.0

    def _refresh_interest(self) -> None:
        """取一次订阅清单并 `ensure()`；provider 异常只计数，绝不抛回 supervisor。"""
        with self._lock:
            fn = self._interest_fn
        if fn is None:
            return
        try:
            codes = fn()
        except Exception:  # noqa: BLE001 - 订阅清单故障不得影响行情订阅
            with self._lock:
                self._interest_errors += 1
            logger.warning("QuoteFeed interest provider 异常（已计数，不中断）", exc_info=True)
            return
        if isinstance(codes, str):      # 容错：provider 只返回一个码
            codes = [codes]
        try:
            self.ensure(codes or ())
        except Exception:  # noqa: BLE001 - ensure 内部只操作内存，理论上不抛
            with self._lock:
                self._interest_errors += 1
            logger.warning("QuoteFeed interest ensure 异常（已计数，不中断）", exc_info=True)

    # ------------------------------------------------------------ 读快照

    def _keys(self, code: str) -> list[str]:
        return code_keys(code, quotes.to_ts_code)
    def quote(self, code: str) -> dict | None:
        """最近一条 QMT tick（**副本**）+ 现算 `fresh` / `age_s`；无或太旧 → None。

        太旧（> 300s）视为不可用：宁可让调用方降级到 eltdx，也不要把收盘前的报价
        当实时价去算委托价。
        """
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
        """批量快照：{输入代码: quote}；取不到的代码**不出现**（不补空壳）。"""
        if isinstance(codes, str):
            codes = [codes]
        out: dict[str, dict] = {}
        for code in codes or ():
            q = self.quote(code)
            if q is not None:
                out[str(code)] = q
        return out

    # ------------------------------------------------------------ 下单行情

    def order_quote(self, ts_code: str) -> dict[str, Any]:
        """旧 8800 `_order_quote` 同口径：eltdx 打底 + **QMT 5 秒内**盘口覆盖。

        覆盖范围严格按任务书 §3.4：`last` / `bids` / `asks` / `quote_time`，
        并用 tick 的 `quote_time` 重算 `fresh`（120s）；`src` 标 `qmt` / `eltdx`。
        `change` / `change_pct` / `stats` 仍按 eltdx 骨架口径（本任务书未要求覆盖）。
        任何异常 → `{}`（调用方按无行情处理，**不抛**）。
        """
        try:
            base = quotes.order_quote(ts_code)
        except Exception as exc:  # noqa: BLE001 - 下单链路不允许因行情抛
            logger.warning("order_quote 取 eltdx 底稿失败: %s: %s", type(exc).__name__, exc)
            return {}
        if not isinstance(base, dict) or not base:
            return {}          # 代码无法归一 / eltdx 全空：沿用 quotes 的 {} 语义
        qm = self.quote(ts_code)
        return apply_order_overlay(base, qm)

    # ------------------------------------------------------------ 状态

    def status(self) -> dict[str, Any]:
        """对外状态（健康检查 / `/_health` 用）；键与任务书 §2.2-7 对齐。"""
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

    # ------------------------------------------------------------ QMT 回调

    def _on_quote(self, datas: Any) -> None:
        """QMT 整推回调（**跑在 xtdata 自己的线程**）：只解析 + 写内存 + 入队。

        三条铁律：不调 listener、不取锁等慢操作以外的东西、不抛。
        """
        evt = self._stop_evt
        if evt is not None and evt.is_set():
            return
        if not self._connected:
            return                       # stop() / 重连中：旧回调一律丢弃
        if not isinstance(datas, dict):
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
        """单条 tick → `{code,last,pre_close,bids,asks,quote_time,ts,fresh}`；坏数据 → None。

        QMT 的 `datas` 形如 `{code: [tick, ...]}`（一批多帧），也兼容单帧 dict
        （测试/老版本接口）。
        """
        return parse_tick(code, payload, now, time.monotonic())

    def _push(self, tick: dict[str, Any]) -> None:
        """入队；满了丢最旧（绝不阻塞回调）。"""
        if enqueue_latest(self._queue, tick):
            with self._lock:
                self._dropped += 1

    # ------------------------------------------------------------ 消费者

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
            except Exception:  # noqa: BLE001 - 消费者不许死
                logger.exception("QuoteFeed 派发异常")
            if self._dispatch_interval_s > 0:
                evt.wait(self._dispatch_interval_s)

    def _drain_once(self, first: dict[str, Any] | None = None) -> int:
        """drain 一次队列并派发（**同步方法，测试用**）；返回派发的标的数。"""
        evt = self._stop_evt
        if evt is not None and evt.is_set():
            return 0                     # stop() 后不得再回调 listener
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

    # ------------------------------------------------------------ supervisor

    def _enter_idle_off_session(self) -> None:
        """盘外进入 IDLE：若曾连着则静默断开，清空错误态，不再空转重连或读订阅清单。"""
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
        """连接（带启动退避）→ 每 `_patrol_s` 巡检一次：补订阅 / 重连 / 断流自愈；盘外 IDLE 休眠。"""
        self._connect_with_retry(evt)
        while not evt.is_set():
            if self._session_gate and not _in_active_window():
                self._enter_idle_off_session()
                evt.wait(OFFSESSION_SUPERVISOR_S)
                continue
            try:
                self._pump_once()
            except Exception:  # noqa: BLE001 - supervisor 不许死
                logger.exception("QuoteFeed supervisor 异常")
            evt.wait(self._patrol_s)

    def _pump_once(self) -> bool:
        """巡检一次（**同步方法，测试用**）；返回是否处于已连接状态。

        做四件事：
        0. 每 `INTEREST_INTERVAL_S` 秒重读一次订阅清单（`set_interest_provider`），
           把新增标的登记为待订阅——**放在连接判断之前**：QMT 没起时也要把清单收进
           `_codes`，否则连上的那一刻只能订阅上一次的旧清单；
        1. 未连接 → 到了节流窗口就再试一次（启动重试耗尽后**永不再放弃**，
           因为 QMT 常常晚于 8810 启动，任务书 §2.2-1）；
        2. 已连接 → `ensure()` 新登记的代码补订阅；
        3. 已连接 + 交易时段 + 超过 `stale_s` 没 tick → unsubscribe/disconnect/connect/全量重订阅。
        """
        now = time.monotonic()
        # 0. 订阅清单定时重读（paper 服务的 wanted_codes()：持仓 + ACTIVE 条件单 + 挂单）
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
        # 2. 增量补订阅
        if codes and codes != subscribed:
            self._subscribe_all()
        # 3. 断流自愈（只看交易时段且已订阅标的；空订阅或非交易时段没有 tick 是正常的）
        if subscribed and _in_session():
            ref = last_tick if last_tick is not None else self._last_connect_mono
            if ref and (now - ref) > self._stale_s and (now - self._last_stale_mono) >= self._reconnect_throttle_s:
                self._last_stale_mono = now
                logger.warning("QuoteFeed 交易时段 %.0fs 无 tick，重连", now - ref)
                self._hard_reconnect()
        return self._connected

    # ------------------------------------------------------------ 连接/订阅

    def _xt(self) -> Any:
        """取行情模块。

        2026-10-26 MIGRATED：QMT `xtdata` → eltdx adapter（同名同签名）。
        保留本方法与返回对象形状：测试通过 `self._xt_module` 注入假模块，契约不变。
        延迟返回（import 期绝不连网）的语义也保留：adapter 首次调用才建连。
        """
        if self._xt_module is not None:
            return self._xt_module
        try:
            import eltdx_adapter as _adapter  # noqa: PLC0415 - 生产路径延迟引入
        except ModuleNotFoundError:
            added: list[str] = []
            for p in (paths.WS / "engine" / "collectors", paths.WS / "engine"):
                s = str(p)
                if p.is_dir() and s not in sys.path:
                    sys.path.append(s)
                    added.append(s)
            try:
                import eltdx_adapter as _adapter  # noqa: PLC0415
            except Exception as exc:  # noqa: BLE001 - 环境缺依赖：记错误、不抛
                self._set_error(f"行情 adapter 不可用: {type(exc).__name__}: {exc}")
                return None
            finally:
                for s in added:
                    if s in sys.path:
                        sys.path.remove(s)
        except Exception as exc:  # noqa: BLE001 - 环境缺依赖：记错误、不抛
            self._set_error(f"行情 adapter 不可用: {type(exc).__name__}: {exc}")
            return None
        self._xt_module = _adapter
        return _adapter

    def _set_error(self, text: str) -> None:
        with self._lock:
            self._error = text
            self._state = "ERROR"

    def _connect_with_retry(self, evt: threading.Event) -> bool:
        """启动阶段：最多 `retry` 次、间隔 `retry_interval_s` 的退避连接；盘外直接 IDLE。

        全部失败**不退出进程**，state=ERROR，交给 supervisor 继续每 60s 重试。
        启动中收到 stop → 立刻返回。
        """
        if self._session_gate and not _in_active_window():
            self._enter_idle_off_session()
            return False
        for attempt in range(1, self._retry + 1):
            if evt.is_set():
                return False
            if self._connect_once():
                return True
            if attempt < self._retry:
                evt.wait(self._retry_interval_s)
        logger.warning("QuoteFeed 启动连接失败（%d 次），转入每 %.0fs 重连",
                       self._retry, self._reconnect_throttle_s)
        return False

    def _connect_once(self) -> bool:
        """单次探活；成功即登记已入码表并（首次）启行情轮询线程。失败 → ERROR（不抛）。"""
        with self._lock:
            self._state = "CONNECTING"
        self._last_connect_mono = time.monotonic()
        # 2026-10-26：QMT `connect()` → eltdx 真实探活。
        # **必须走 `self._xt()`**：探活/取数/断开三处都从注入模块取，测试才能在
        # 不改代码的前提下把行情源整个替掉。上一版直接 `from eltdx_adapter import qmt_port_open`，
        # 接缝被绕过了 —— 6 条 feed 单测因为“探活看不到假模块”而红。
        xt = self._xt()
        if xt is None:
            return False                       # `_xt()` 已写 ERROR
        try:
            probe_xt_ready(xt)
        except Exception as exc:  # noqa: BLE001 - 行情源没起是常态，记错误继续等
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
        logger.info("QuoteFeed 行情源就绪（eltdx）")
        self._subscribe_all()
        if need_start:
            poll_th = threading.Thread(
                target=self._poll_loop,
                args=(stop_evt,),
                daemon=True,
                name="quote-feed-poll",
            )
            with self._lock:
                self._poll_thread = poll_th
            poll_th.start()
        return True

    def _subscribe_all(self) -> bool:
        """登记待轮询代码（MIGRATED 2026-10-26）。

        原实现调 xtdata `subscribe_whole_quote`（推送式）；QMT 关闭后改为**只登记码表**，
        由 `_poll_loop` 统一拉取后派给 `_on_quote`（派发/撮合/条件单逻辑一行未改）。

        保留原设计的关键约束（仍适用）：只处理「新增」代码，不重复登记 ——
        原注释里的教训是「重复订阅会导致同一 tick 被派发 N 次 → 撮合重复评估」；
        轮询下同样成立（重复派发会重复评估），所以 `codes - subscribed` 保留。
        """
        with self._lock:
            new_codes = compute_new_subscriptions(self._codes, self._subscribed)
        if not new_codes:
            return True                 # 无新增不订阅（任务书 §2.2-2）
        with self._lock:
            self._subscribed |= set(new_codes)
            self._error = None
            if self._connected:
                self._state = "CONNECTED"
        logger.info("QuoteFeed 登记 %d 只（累计 %d）", len(new_codes), len(self._subscribed))
        return True

    def _poll_once(self) -> bool:
        """拉一轮行情并派发（**同步方法，测试用**）。返回本轮是否有数据。

        与 `_poll_loop` 拆开是为了可测：线程里的循环只能靠 sleep 节奏碰运气，
        而派发/合并/撑合语义需要确定性驱动（同 `_pump_once` 的做法）。
        """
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
        """行情轮询线程（MIGRATED 2026-10-26）：交易时段且有订阅时 1s 一轮，其余 5s 休眠。"""
        while True:
            cur_evt = evt or self._stop_evt
            if cur_evt is not None and cur_evt.is_set():
                break
            with self._lock:
                has_subs = bool(self._subscribed)
            active = has_subs and _in_session()
            if active:
                try:
                    self._poll_once()
                except Exception as exc:  # noqa: BLE001 - 单轮失败不杀线程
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
        """停机清理（MIGRATED 2026-10-26）：轮询无订阅句柄，只需清空登记。"""
        with self._lock:
            self._seqs = []
            self._seq = 0

    def _disconnect_quiet(self) -> None:
        """断开当前行情连接（MIGRATED 2026-10-26：走 `self._xt()` 接缝）。"""
        xt = self._xt()
        fn = getattr(xt, "disconnect", None) if xt is not None else None
        if not callable(fn):
            return
        try:
            fn()
        except Exception:  # noqa: BLE001
            pass

    def _hard_reconnect(self) -> bool:
        """断流自愈（MIGRATED 2026-10-26）：清登记 → 断连接 → 重建 → 拉一轮验证。"""
        self._unsubscribe_quiet()
        self._disconnect_quiet()
        with self._lock:
            self._connected = False
            self._subscribed = set()
            self._seq = 0
            self._seqs = []
        return self._connect_once()


# ---------------------------------------------------------------- 单例


_FEED_LOCK = threading.Lock()
_FEED: QuoteFeed | None = None


def get_feed() -> QuoteFeed:
    """进程单例（`create_app` / `ctx.feed` / 编辑器都用同一个）。"""
    global _FEED
    with _FEED_LOCK:
        if _FEED is None:
            _FEED = QuoteFeed()
        return _FEED


def reset_feed() -> None:
    """测试用：停掉并丢弃单例（下一次 `get_feed()` 重新建）。"""
    global _FEED
    with _FEED_LOCK:
        feed = _FEED
        _FEED = None
    if feed is not None:
        try:
            feed.stop()
        except Exception:  # noqa: BLE001 - 清理路径不抛
            pass
