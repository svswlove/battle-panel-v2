# -*- coding: utf-8 -*-
"""统一实时行情中枢（LiveQuoteHub）：限频单飞、收盘定格落盘、5分钟涨速（quotes_tdx）。"""
from __future__ import annotations

import datetime as _dt
import logging
import threading
import time
from collections import deque
from typing import Any, Iterable, Sequence

from app.plugins.quotes_tdx import client as _cli
from app.plugins.quotes_tdx import live_fetch as _fetch
from app.plugins.quotes_tdx import live_storage as _store
from app.plugins.quotes_tdx.live_helpers import (
    ADHOC_TTL_S,
    ASHARES_INTERVAL_S,
    BREADTH_PSEUDO_CODES,
    CLOSE_FREEZE_HMS,
    CORE_INDICES_TS,
    ETF_STAGGER_S,
    ETFS_INTERVAL_S,
    FAIL_BACKOFF_S,
    INDICES_INTERVAL_S,
    LOOP_TICK_S,
    LUNCH_END_HM,
    LUNCH_START_HM,
    MAX_WAIT_S,
    MORNING_CLOSE_HM,
    OFFSESSION_TICK_S,
    RING_MAX_FRAMES_INDEX,
    RING_MAX_FRAMES_STOCK,
    SNAP_BATCH_SIZE,
    _FallbackTradeClock,
    _GroupState,
    _cache_dir,
    _compute_pct_5m_from_ring,
    _is_etf_ts,
)

logger = logging.getLogger("panel_v2.plugin.quotes_tdx.live_hub")

_TRADE_CLOCK_OVERRIDE: Any = None


def set_trade_clock(tc: Any) -> None:
    global _TRADE_CLOCK_OVERRIDE
    _TRADE_CLOCK_OVERRIDE = tc


def _tc() -> Any:
    if _TRADE_CLOCK_OVERRIDE is not None:
        return _TRADE_CLOCK_OVERRIDE
    ctx = _cli.get_context()
    return ctx.trade_clock if ctx is not None else _FallbackTradeClock


class LiveQuoteHub:
    """全进程唯一实时行情缓存中枢（线程安全，限频单飞，盘后定格零轮询）。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._disk_lock = threading.Lock()
        self._trade_date: str | None = None
        self._asof: str | None = None
        self._source_tag: str = "live_quotes:empty"

        self._quotes: dict[str, dict[str, Any]] = {}
        self._code_group: dict[str, str] = {}
        self._rings: dict[str, deque[tuple[float, dict[str, float]]]] = {
            "ashares": deque(maxlen=RING_MAX_FRAMES_STOCK),
            "etfs": deque(maxlen=RING_MAX_FRAMES_STOCK),
            "indices": deque(maxlen=RING_MAX_FRAMES_INDEX),
        }
        self._groups: dict[str, _GroupState] = {
            "ashares": _GroupState("ashares", ASHARES_INTERVAL_S),
            "etfs": _GroupState("etfs", ETFS_INTERVAL_S),
            "indices": _GroupState("indices", INDICES_INTERVAL_S),
            "adhoc": _GroupState("adhoc", ADHOC_TTL_S),
        }
        self._adhoc_seen: dict[str, float] = {}
        self._etf_universe_date: str | None = None
        self._etf_universe: list[str] = []

        self._last_disk_save_mono: float = 0.0
        self._last_disk_save_at: str | None = None
        self._last_ring_save_mono: float = 0.0
        self._last_ring_save_at: str | None = None

        self._stop_evt: threading.Event | None = None
        self._thread: threading.Thread | None = None
        self._started: bool = False

    def start(self) -> None:
        with self._lock:
            if self._started and self._thread is not None and self._thread.is_alive():
                return
            self._stop_evt = threading.Event()
            self._started = True
            th = threading.Thread(
                target=self._bg_loop, args=(self._stop_evt,),
                name="panel-v2-live-quotes", daemon=True,
            )
            self._thread = th
        th.start()

    def stop(self) -> None:
        with self._lock:
            if not self._started:
                return
            self._started = False
            evt, th = self._stop_evt, self._thread
            self._thread = None
        if evt is not None:
            evt.set()
        if th is not None and th is not threading.current_thread():
            try:
                th.join(timeout=2.0)
            except Exception:  # noqa: BLE001
                pass

    def _next_loop_wait_s(self, now: _dt.datetime | None = None) -> float:
        cur = now or _dt.datetime.now()
        phase = _tc().market_phase(cur)
        if phase == "non_trading":
            return OFFSESSION_TICK_S
        if phase == "pre_open":
            return OFFSESSION_TICK_S if (cur.hour, cur.minute) < (9, 23) else LOOP_TICK_S
        if phase == "post_close":
            with self._lock:
                if all(self._groups[k].frozen_close for k in ("ashares", "etfs", "indices")):
                    return OFFSESSION_TICK_S
        return LOOP_TICK_S

    def _bg_loop(self, evt: threading.Event) -> None:
        while not evt.is_set():
            try:
                self._bg_tick()
            except Exception:  # noqa: BLE001
                logger.exception("LiveQuoteHub 后台巡检异常")
            evt.wait(self._next_loop_wait_s())

    def _bg_tick(self, now: _dt.datetime | None = None) -> None:
        cur = now or _dt.datetime.now()
        if _tc().market_phase(cur) in ("pre_open", "non_trading"):
            return
        with self._lock:
            self._ensure_day_locked(cur.strftime("%Y%m%d"), cur)
        now_mono = time.monotonic()
        if self._should_sweep_group("indices", cur, now_mono):
            self._trigger_group_sweep("indices", cur, wait_s=0.0)
        if self._should_sweep_group("ashares", cur, now_mono):
            self._trigger_group_sweep("ashares", cur, wait_s=0.0)
        if self._should_sweep_group("etfs", cur, now_mono):
            with self._lock:
                ash = self._groups["ashares"]
                ash_recent = ash.inflight or (ash.last_ok_mono > 0 and (now_mono - ash.last_ok_mono) < ETF_STAGGER_S)
            if not ash_recent or self._is_close_freeze_window(cur):
                self._trigger_group_sweep("etfs", cur, wait_s=0.0)

    def _reset_day_state_locked(self, date8: str) -> None:
        self._trade_date, self._asof, self._source_tag = date8, None, "live_quotes:empty"
        self._quotes.clear()
        self._code_group.clear()
        for ring in self._rings.values():
            ring.clear()
        for grp in self._groups.values():
            grp.last_ok_mono = grp.last_fail_mono = 0.0
            grp.last_ok_at = grp.last_ok_hm = grp.last_error = None
            grp.frozen_close = False
        self._adhoc_seen.clear()
        self._etf_universe_date, self._etf_universe = None, []
        self._last_disk_save_mono = self._last_ring_save_mono = 0.0

    def _ensure_day_locked(self, today8: str, cur: _dt.datetime) -> None:
        if self._trade_date == today8:
            return
        self._reset_day_state_locked(today8)
        loaded = _store.load_disk_locked(self, today8)
        _store.load_ring_disk_locked(self, today8)
        if not loaded:
            _store.seed_from_panel_disk_locked(self, today8, _tc())

    def _persist_disk_if_due(self, cur: _dt.datetime, *, force_quotes: bool = False) -> None:
        _store.persist_disk_if_due(self, cur, _tc(), force_quotes=force_quotes)

    @staticmethod
    def _is_close_freeze_window(cur: _dt.datetime) -> bool:
        return (cur.hour, cur.minute, cur.second) >= CLOSE_FREEZE_HMS

    @staticmethod
    def _is_lunch_break(cur: _dt.datetime) -> bool:
        return LUNCH_START_HM <= (cur.hour, cur.minute) <= LUNCH_END_HM

    def _should_sweep_group(self, group: str, cur: _dt.datetime, now_mono: float) -> bool:
        tc = _tc()
        if tc.market_phase(cur) in ("pre_open", "non_trading"):
            return False
        with self._lock:
            st = self._groups.get(group)
            if st is None or st.frozen_close or st.inflight:
                return False
            if st.last_fail_mono > 0 and (now_mono - st.last_fail_mono) < FAIL_BACKOFF_S:
                return False
            if self._is_close_freeze_window(cur):
                return True
            if self._is_lunch_break(cur):
                if st.last_ok_hm is not None and st.last_ok_hm >= MORNING_CLOSE_HM:
                    return False
                return st.last_ok_mono == 0.0
            if not tc.in_continuous_session(cur):
                return False
            return st.last_ok_mono == 0.0 or (now_mono - st.last_ok_mono) >= st.min_interval_s

    def _trigger_group_sweep(self, group: str, cur: _dt.datetime, *, wait_s: float = 0.0) -> threading.Event | None:
        now_mono = time.monotonic()
        ev: threading.Event | None = None
        is_leader = False
        with self._lock:
            st = self._groups[group]
            if st.frozen_close:
                return None
            if st.inflight:
                ev = st.inflight_event
            elif self._should_sweep_group(group, cur, now_mono):
                ev = threading.Event()
                st.inflight, st.inflight_event, is_leader = True, ev, True
            else:
                return None
        if is_leader:
            threading.Thread(target=self._run_group_sweep, args=(group, cur, ev), name=f"panel-v2-lq-{group}", daemon=True).start()
        if wait_s > 0 and ev is not None:
            ev.wait(timeout=min(float(wait_s), MAX_WAIT_S))
        return ev

    def sweep_group(self, group: str, now: _dt.datetime | None = None) -> int:
        cur = now or _dt.datetime.now()
        if _tc().market_phase(cur) in ("pre_open", "non_trading"):
            return 0
        with self._lock:
            self._ensure_day_locked(cur.strftime("%Y%m%d"), cur)
            st = self._groups.get(group)
            if st is None or st.frozen_close:
                return 0
            if st.inflight:
                ev, is_leader = st.inflight_event, False
            else:
                ev = threading.Event()
                st.inflight, st.inflight_event, is_leader = True, ev, True
        if not is_leader:
            if ev is not None:
                ev.wait(timeout=MAX_WAIT_S)
            return 0
        return self._run_group_sweep(group, cur, ev)

    def _run_group_sweep(self, group: str, cur: _dt.datetime, ev: threading.Event | None) -> int:
        today8, asof_str = cur.strftime("%Y%m%d"), cur.strftime("%Y-%m-%d %H:%M:%S")
        phase, freeze_this = _tc().market_phase(cur), self._is_close_freeze_window(cur)
        updated, err_msg = 0, None
        try:
            if group == "ashares":
                parsed = _fetch.fetch_ashares(asof_str, phase)
            elif group == "etfs":
                parsed = _fetch.fetch_etfs(self, today8, asof_str, phase)
            elif group == "indices":
                parsed = _fetch.fetch_indices(asof_str, phase)
            else:
                parsed = []
            if parsed:
                updated = self._commit_records(group=group, today8=today8, cur=cur, asof_str=asof_str, parsed=parsed, freeze_close=freeze_this)
            else:
                err_msg = "empty_response"
            if updated > 0:
                ok_mono = time.monotonic()
                with self._lock:
                    st = self._groups[group]
                    st.last_ok_mono, st.last_ok_at, st.last_ok_hm = ok_mono, asof_str, (cur.hour, cur.minute)
                    st.last_fail_mono, st.last_error = 0.0, None
                    st.sweep_count += 1
                    if freeze_this:
                        st.frozen_close = True
                self._persist_disk_if_due(cur, force_quotes=freeze_this)
        except Exception as exc:  # noqa: BLE001
            err_msg = f"{type(exc).__name__}: {exc}"
            logger.warning("LiveQuoteHub %s 采集失败: %s", group, err_msg)
        finally:
            with self._lock:
                st = self._groups[group]
                if updated == 0:
                    st.last_fail_mono, st.last_error = time.monotonic(), err_msg or "no_valid_records"
                    st.error_count += 1
                st.inflight = False
                if st.inflight_event is ev:
                    st.inflight_event = None
                if ev is not None:
                    ev.set()
        return updated

    def _fetch_adhoc_missing(self, missing_ts: Sequence[str], cur: _dt.datetime, *, wait_s: float) -> None:
        phase = _tc().market_phase(cur)
        if phase in ("pre_open", "non_trading"):
            return
        today8, now_mono, freeze_now = cur.strftime("%Y%m%d"), time.monotonic(), self._is_close_freeze_window(cur)
        with self._lock:
            st = self._groups["adhoc"]
            if st.last_fail_mono > 0 and (now_mono - st.last_fail_mono) < FAIL_BACKOFF_S:
                return
            glbs, picked_ts = [], []
            for ts in missing_ts:
                last_seen = self._adhoc_seen.get(ts, 0.0)
                if (freeze_now and last_seen < 0) or (not freeze_now and last_seen > 0 and (now_mono - last_seen) < ADHOC_TTL_S):
                    continue
                g = _cli.normalize(ts)
                if g:
                    glbs.append(g)
                    picked_ts.append(ts)
            if not glbs:
                return
            if st.inflight:
                ev, is_leader = st.inflight_event, False
            else:
                ev = threading.Event()
                st.inflight, st.inflight_event, is_leader = True, ev, True
        if not is_leader:
            if wait_s > 0 and ev is not None:
                ev.wait(timeout=min(float(wait_s), MAX_WAIT_S))
            return

        def _worker() -> None:
            asof_str, updated, err_msg = cur.strftime("%Y-%m-%d %H:%M:%S"), 0, None
            try:
                parsed = _fetch.fetch_snapshots_batched(glbs, asof_str=asof_str, phase=phase, source="eltdx:live_hub")
                if parsed:
                    updated = self._commit_records(group="adhoc", today8=today8, cur=cur, asof_str=asof_str, parsed=parsed, freeze_close=freeze_now)
                if updated > 0:
                    ok_mono = time.monotonic()
                    with self._lock:
                        st_i = self._groups["adhoc"]
                        for ts in picked_ts:
                            self._adhoc_seen[ts] = -1.0 if freeze_now else ok_mono
                        st_i.last_ok_mono, st_i.last_ok_at, st_i.last_error = ok_mono, asof_str, None
                        st_i.sweep_count += 1
                    self._persist_disk_if_due(cur, force_quotes=freeze_now)
            except Exception as exc:  # noqa: BLE001
                err_msg = f"{type(exc).__name__}: {exc}"
                logger.warning("LiveQuoteHub adhoc 补采失败: %s", err_msg)
            finally:
                done_mono = time.monotonic()
                with self._lock:
                    st_i = self._groups["adhoc"]
                    if updated == 0:
                        for ts in picked_ts:
                            self._adhoc_seen[ts] = -1.0 if freeze_now else done_mono
                        if err_msg:
                            st_i.last_fail_mono, st_i.last_error = done_mono, err_msg
                            st_i.error_count += 1
                    st_i.inflight = False
                    if st_i.inflight_event is ev:
                        st_i.inflight_event = None
                    if ev is not None:
                        ev.set()

        threading.Thread(target=_worker, name="panel-v2-lq-adhoc", daemon=True).start()
        if wait_s > 0 and ev is not None:
            ev.wait(timeout=min(float(wait_s), MAX_WAIT_S))

    def _commit_records(
        self, *, group: str, today8: str, cur: _dt.datetime, asof_str: str,
        parsed: Sequence[tuple[str, dict[str, Any], float | None]], freeze_close: bool,
    ) -> int:
        t_now = _tc().session_elapsed_seconds(cur)
        with self._lock:
            if self._trade_date != today8:
                self._ensure_day_locked(today8, cur)
            ring_key = group if group in self._rings else None
            ring_snapshot = list(self._rings[ring_key]) if ring_key else []
            new_frame: dict[str, float] = {}
            count = 0
            for ts_code, rec, tdx_speed in parsed:
                px, prev_rec = rec.get("price"), self._quotes.get(ts_code)
                if ring_key is not None and px is not None and float(px) > 0 and ts_code not in BREADTH_PSEUDO_CODES:
                    new_frame[ts_code] = float(px)
                if ts_code in BREADTH_PSEUDO_CODES:
                    rec["pct_5m"], rec["pct_5m_source"] = None, None
                else:
                    use_ring = ring_snapshot if ring_key is not None else list(
                        self._rings["etfs" if _is_etf_ts(ts_code) else ("indices" if ts_code in CORE_INDICES_TS else "ashares")]
                    )
                    p5, p5_src = _compute_pct_5m_from_ring(use_ring, t_now, ts_code, px, tdx_speed)
                    if p5 is None and prev_rec is not None and prev_rec.get("pct_5m") is not None:
                        rec["pct_5m"], rec["pct_5m_source"] = prev_rec.get("pct_5m"), prev_rec.get("pct_5m_source")
                    else:
                        rec["pct_5m"], rec["pct_5m_source"] = p5, p5_src
                self._quotes[ts_code] = rec
                if group != "adhoc":
                    self._code_group[ts_code] = group
                elif ts_code not in self._code_group:
                    self._code_group[ts_code] = "indices" if ts_code in CORE_INDICES_TS else ("etfs" if _is_etf_ts(ts_code) else "adhoc")
                count += 1
            if ring_key is not None and new_frame:
                ring = self._rings[ring_key]
                if ring and abs(t_now - ring[-1][0]) < 5.0:
                    ring[-1] = (t_now, new_frame)
                else:
                    ring.append((t_now, new_frame))
            if count > 0:
                self._asof, self._source_tag = asof_str, "live_quotes"
            return count

    def live_snapshot(
        self, codes: Iterable[str] | None = None, *, include_etf: bool = False,
        allow_fetch: bool = True, wait_s: float = 0.0, now: _dt.datetime | None = None,
        for_date: str | None = None,
    ) -> dict[str, Any]:
        tc = _tc()
        cur = now or _dt.datetime.now()
        phase = tc.market_phase(cur)
        if phase in ("pre_open", "non_trading"):
            req_d8 = tc.normalize_date8(for_date) if for_date else None
            if req_d8:
                return _store.read_disk_for_date(req_d8, phase, codes, include_etf)
            return {"trade_date": None, "asof": None, "phase": phase, "frozen_close": False, "source": "live_quotes:empty", "count": 0, "quotes": {}}
        today8 = cur.strftime("%Y%m%d")
        req_d8 = tc.normalize_date8(for_date) if for_date else None
        if req_d8 and req_d8 != today8:
            return _store.read_disk_for_date(req_d8, phase, codes, include_etf)
        with self._lock:
            self._ensure_day_locked(today8, cur)
        now_mono = time.monotonic()
        want_list: list[str] | None = None
        if codes is not None:
            if isinstance(codes, str):
                codes = [codes]
            want_list = list(dict.fromkeys(ts for raw in codes if (ts := _cli.to_ts_code(str(raw or "")))))

        if allow_fetch:
            freeze_now = self._is_close_freeze_window(cur)
            if want_list is None:
                with self._lock:
                    has_a = self._groups["ashares"].sweep_count > 0 or (self._source_tag == "live_quotes:disk" and any(g == "ashares" for g in self._code_group.values()))
                    has_e = self._groups["etfs"].sweep_count > 0 or (self._source_tag == "live_quotes:disk" and any(g == "etfs" for g in self._code_group.values()))
                    has_i = self._groups["indices"].sweep_count > 0 or (self._source_tag == "live_quotes:disk" and any(g == "indices" for g in self._code_group.values()))
                wait_events: list[threading.Event] = []
                group_targets = [("ashares", has_a), ("indices", has_i)]
                if include_etf:
                    group_targets.append(("etfs", has_e))
                for g, has_g in group_targets:
                    ev = self._trigger_group_sweep(g, cur, wait_s=0.0)
                    if wait_s > 0 and not has_g and ev is not None:
                        wait_events.append(ev)
                if wait_events:
                    deadline = time.monotonic() + min(float(wait_s), MAX_WAIT_S)
                    for ev in wait_events:
                        if (rem := deadline - time.monotonic()) <= 0:
                            break
                        ev.wait(timeout=rem)
            elif want_list:
                with self._lock:
                    missing = [ts for ts in want_list if ts not in self._quotes]
                    stale_adhoc = [
                        ts for ts in want_list
                        if ts in self._quotes and self._code_group.get(ts) == "adhoc"
                        and ((freeze_now and self._adhoc_seen.get(ts, 0.0) >= 0) or (not freeze_now and tc.in_continuous_session(cur) and (now_mono - self._adhoc_seen.get(ts, 0.0)) >= ADHOC_TTL_S))
                    ]
                if all(ts in CORE_INDICES_TS for ts in want_list):
                    self._trigger_group_sweep("indices", cur, wait_s=(wait_s if missing else 0.0))
                elif missing:
                    if len(missing) > SNAP_BATCH_SIZE * 2:
                        wait_m: list[threading.Event] = []
                        if any(not _is_etf_ts(ts) and ts not in CORE_INDICES_TS for ts in missing):
                            if (ev := self._trigger_group_sweep("ashares", cur, wait_s=0.0)) is not None and wait_s > 0:
                                wait_m.append(ev)
                        if any(_is_etf_ts(ts) for ts in missing):
                            if (ev := self._trigger_group_sweep("etfs", cur, wait_s=0.0)) is not None and wait_s > 0:
                                wait_m.append(ev)
                        if wait_m:
                            deadline = time.monotonic() + min(float(wait_s), MAX_WAIT_S)
                            for ev in wait_m:
                                if (rem := deadline - time.monotonic()) <= 0:
                                    break
                                ev.wait(timeout=rem)
                    else:
                        self._fetch_adhoc_missing(missing, cur, wait_s=wait_s)
                else:
                    groups_touched = {self._code_group.get(ts, "ashares") for ts in want_list}
                    for g in ("indices", "ashares", "etfs"):
                        if g in groups_touched:
                            self._trigger_group_sweep(g, cur, wait_s=0.0)
                    if stale_adhoc:
                        self._fetch_adhoc_missing(stale_adhoc, cur, wait_s=0.0)

        with self._lock:
            out_q: dict[str, dict[str, Any]] = {}
            if want_list is not None:
                for ts in want_list:
                    if (rec := self._quotes.get(ts)) is not None:
                        out_q[ts] = dict(rec)
                if not want_list:
                    frozen = False
                elif all(ts in CORE_INDICES_TS for ts in want_list):
                    frozen = self._groups["indices"].frozen_close
                elif all(_is_etf_ts(ts) for ts in want_list):
                    frozen = self._groups["etfs"].frozen_close or all(self._adhoc_seen.get(ts, 0.0) < 0 for ts in want_list)
                else:
                    frozen = bool(out_q) and all(
                        (self._groups[grp].frozen_close if (grp := self._code_group.get(ts)) in ("ashares", "etfs", "indices") else self._adhoc_seen.get(ts, 0.0) < 0)
                        for ts in want_list
                    )
            else:
                for ts, rec in self._quotes.items():
                    if not include_etf and self._code_group.get(ts) == "etfs":
                        continue
                    out_q[ts] = dict(rec)
                frozen = self._groups["ashares"].frozen_close and (not include_etf or self._groups["etfs"].frozen_close)
            return {
                "trade_date": self._trade_date if out_q else today8, "asof": self._asof,
                "phase": phase, "frozen_close": bool(frozen),
                "source": self._source_tag if out_q else "live_quotes:empty",
                "count": len(out_q), "quotes": out_q,
            }

    def live_quotes_map(self, codes: Iterable[str] | None = None, **kwargs: Any) -> dict[str, dict[str, Any]]:
        return self.live_snapshot(codes, **kwargs)["quotes"]

    def live_quote(self, code: str, **kwargs: Any) -> dict[str, Any] | None:
        ts = _cli.to_ts_code(str(code or ""))
        if not ts:
            return None
        kwargs.pop("include_etf", None)
        return self.live_quotes_map([ts], include_etf=True, **kwargs).get(ts)

    def live_indices(self, **kwargs: Any) -> dict[str, dict[str, Any]]:
        kwargs.pop("include_etf", None)
        qmap = self.live_quotes_map(list(CORE_INDICES_TS), include_etf=False, **kwargs)
        return {ts: {**rec, "last": rec.get("price")} for ts, rec in qmap.items()}

    def status(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        return _store.build_hub_status(self, now or _dt.datetime.now(), _tc(), time.monotonic())

    def reset(self) -> None:
        live_reset()


_HUB_LOCK = threading.Lock()
_HUB: LiveQuoteHub | None = None


def get_hub() -> LiveQuoteHub:
    global _HUB
    with _HUB_LOCK:
        if _HUB is None:
            _HUB = LiveQuoteHub()
        return _HUB


def start_hub() -> LiveQuoteHub:
    hub = get_hub()
    hub.start()
    return hub


def stop_hub() -> None:
    with _HUB_LOCK:
        hub = _HUB
    if hub is not None:
        hub.stop()


def live_status(now: _dt.datetime | None = None) -> dict[str, Any]:
    return get_hub().status(now=now)


def live_reset() -> None:
    global _HUB
    with _HUB_LOCK:
        hub = _HUB
        _HUB = None
    if hub is not None:
        try:
            hub.stop()
        except Exception:  # noqa: BLE001
            pass
