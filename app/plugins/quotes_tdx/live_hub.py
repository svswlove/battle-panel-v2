# -*- coding: utf-8 -*-
"""统一实时行情中枢（LiveQuoteHub）：限频单飞、收盘定格落盘、5分钟涨速（quotes_tdx）。"""
from __future__ import annotations

import datetime as _dt
import logging
import threading
import time
from collections import deque
from typing import Any, Iterable, Sequence

from app.plugins.quotes_tdx import client as _cli, live_fetch as _fetch, live_storage as _store
from app.plugins.quotes_tdx.live_helpers import (
    ADHOC_TTL_S, ASHARES_INTERVAL_S, BREADTH_PSEUDO_CODES, CLOSE_FREEZE_HMS,
    CORE_INDICES_TS, ETF_STAGGER_S, ETFS_INTERVAL_S, FAIL_BACKOFF_S,
    INDICES_INTERVAL_S, LOOP_TICK_S, LUNCH_END_HM, LUNCH_START_HM, MAX_WAIT_S,
    MORNING_CLOSE_HM, OFFSESSION_TICK_S, RING_MAX_FRAMES_INDEX, RING_MAX_FRAMES_STOCK,
    SNAP_BATCH_SIZE, _FallbackTradeClock, _GroupState, _compute_pct_5m_from_ring, _is_etf_ts,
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


def _wait_events(events: Sequence[threading.Event], wait_s: float) -> None:
    if not events or wait_s <= 0:
        return
    deadline = time.monotonic() + min(float(wait_s), MAX_WAIT_S)
    for ev in events:
        if (rem := deadline - time.monotonic()) <= 0:
            break
        ev.wait(timeout=rem)


class LiveQuoteHub:
    """全进程唯一实时行情缓存中枢（线程安全，限频单飞，盘后定格零轮询）。"""

    def __init__(self) -> None:
        self._lock, self._disk_lock = threading.RLock(), threading.Lock()
        self._trade_date: str | None = None
        self._asof: str | None = None
        self._source_tag = "live_quotes:empty"
        self._quotes: dict[str, dict[str, Any]] = {}
        self._code_group: dict[str, str] = {}
        self._rings = {
            "ashares": deque(maxlen=RING_MAX_FRAMES_STOCK),
            "etfs": deque(maxlen=RING_MAX_FRAMES_STOCK),
            "indices": deque(maxlen=RING_MAX_FRAMES_INDEX),
        }
        self._groups = {
            "ashares": _GroupState("ashares", ASHARES_INTERVAL_S),
            "etfs": _GroupState("etfs", ETFS_INTERVAL_S),
            "indices": _GroupState("indices", INDICES_INTERVAL_S),
            "adhoc": _GroupState("adhoc", ADHOC_TTL_S),
        }
        self._adhoc_seen: dict[str, float] = {}
        self._etf_universe_date: str | None = None
        self._etf_universe: list[str] = []
        self._last_disk_save_mono = self._last_ring_save_mono = 0.0
        self._last_disk_save_at = self._last_ring_save_at = None
        self._stop_evt: threading.Event | None = None
        self._thread: threading.Thread | None = None
        self._started = False

    def start(self) -> None:
        with self._lock:
            if self._started and self._thread is not None and self._thread.is_alive():
                return
            self._stop_evt, self._started = threading.Event(), True
            th = self._thread = threading.Thread(target=self._bg_loop, args=(self._stop_evt,), name="panel-v2-live-quotes", daemon=True)
        th.start()

    def stop(self) -> None:
        with self._lock:
            if not self._started:
                return
            self._started, evt, th, self._thread = False, self._stop_evt, self._thread, None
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
        if phase == "non_trading" or (phase == "pre_open" and (cur.hour, cur.minute) < (9, 23)):
            return OFFSESSION_TICK_S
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
        for grp in ("indices", "ashares"):
            if self._should_sweep_group(grp, cur, now_mono):
                self._trigger_group_sweep(grp, cur)
        if self._should_sweep_group("etfs", cur, now_mono):
            with self._lock:
                ash = self._groups["ashares"]
                ash_recent = ash.inflight or (ash.last_ok_mono > 0 and (now_mono - ash.last_ok_mono) < ETF_STAGGER_S)
            if not ash_recent or self._is_close_freeze_window(cur):
                self._trigger_group_sweep("etfs", cur)

    def _ensure_day_locked(self, today8: str, cur: _dt.datetime) -> None:
        if self._trade_date == today8:
            return
        self._trade_date, self._asof, self._source_tag = today8, None, "live_quotes:empty"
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
    def _acquire_inflight_locked(st: _GroupState) -> tuple[threading.Event | None, bool]:
        if st.inflight:
            return st.inflight_event, False
        ev = threading.Event()
        st.inflight, st.inflight_event = True, ev
        return ev, True

    @staticmethod
    def _finish_inflight_locked(st: _GroupState, ev: threading.Event | None) -> None:
        st.inflight = False
        if st.inflight_event is ev:
            st.inflight_event = None
        if ev is not None:
            ev.set()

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
            if LUNCH_START_HM <= (cur.hour, cur.minute) <= LUNCH_END_HM:
                return st.last_ok_mono == 0.0 and not (st.last_ok_hm is not None and st.last_ok_hm >= MORNING_CLOSE_HM)
            return tc.in_continuous_session(cur) and (st.last_ok_mono == 0.0 or (now_mono - st.last_ok_mono) >= st.min_interval_s)

    def _trigger_group_sweep(self, group: str, cur: _dt.datetime, *, wait_s: float = 0.0) -> threading.Event | None:
        now_mono = time.monotonic()
        with self._lock:
            st = self._groups[group]
            if st.frozen_close:
                return None
            if st.inflight:
                ev, is_leader = st.inflight_event, False
            elif self._should_sweep_group(group, cur, now_mono):
                ev, is_leader = self._acquire_inflight_locked(st)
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
            ev, is_leader = self._acquire_inflight_locked(st)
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
            fetchers = {
                "ashares": lambda: _fetch.fetch_ashares(asof_str, phase),
                "etfs": lambda: _fetch.fetch_etfs(self, today8, asof_str, phase),
                "indices": lambda: _fetch.fetch_indices(asof_str, phase),
            }
            parsed = fetchers[group]() if group in fetchers else []
            if parsed:
                updated = self._commit_records(group=group, today8=today8, cur=cur, asof_str=asof_str, parsed=parsed)
            else:
                err_msg = "empty_response"
            if updated > 0:
                ok_mono = time.monotonic()
                with self._lock:
                    st = self._groups[group]
                    st.last_ok_mono, st.last_ok_at, st.last_ok_hm = ok_mono, asof_str, (cur.hour, cur.minute)
                    st.last_fail_mono, st.last_error, st.sweep_count = 0.0, None, st.sweep_count + 1
                    if freeze_this:
                        st.frozen_close = True
                _store.persist_disk_if_due(self, cur, _tc(), force_quotes=freeze_this)
        except Exception as exc:  # noqa: BLE001
            err_msg = f"{type(exc).__name__}: {exc}"
            logger.warning("LiveQuoteHub %s 采集失败: %s", group, err_msg)
        finally:
            with self._lock:
                st = self._groups[group]
                if updated == 0:
                    st.last_fail_mono, st.last_error, st.error_count = time.monotonic(), err_msg or "no_valid_records", st.error_count + 1
                self._finish_inflight_locked(st, ev)
        return updated

    def _fetch_adhoc_missing(self, missing_ts: Sequence[str], cur: _dt.datetime, *, wait_s: float) -> None:
        if (phase := _tc().market_phase(cur)) in ("pre_open", "non_trading"):
            return
        today8, now_mono, freeze_now = cur.strftime("%Y%m%d"), time.monotonic(), self._is_close_freeze_window(cur)
        with self._lock:
            st = self._groups["adhoc"]
            if st.last_fail_mono > 0 and (now_mono - st.last_fail_mono) < FAIL_BACKOFF_S:
                return
            pairs = [
                (g, ts) for ts in missing_ts
                if not ((freeze_now and (ls := self._adhoc_seen.get(ts, 0.0)) < 0) or (not freeze_now and ls > 0 and (now_mono - ls) < ADHOC_TTL_S))
                and (g := _cli.normalize(ts))
            ]
            if not pairs:
                return
            ev, is_leader = self._acquire_inflight_locked(st)
        if not is_leader:
            if wait_s > 0 and ev is not None:
                ev.wait(timeout=min(float(wait_s), MAX_WAIT_S))
            return
        glbs, picked_ts = [g for g, _ in pairs], [ts for _, ts in pairs]

        def _worker() -> None:
            asof_str, updated, err_msg = cur.strftime("%Y-%m-%d %H:%M:%S"), 0, None
            try:
                if parsed := _fetch.fetch_snapshots_batched(glbs, asof_str=asof_str, phase=phase, source="eltdx:live_hub"):
                    updated = self._commit_records(group="adhoc", today8=today8, cur=cur, asof_str=asof_str, parsed=parsed)
                if updated > 0:
                    ok_mono = time.monotonic()
                    with self._lock:
                        st_i = self._groups["adhoc"]
                        for ts in picked_ts:
                            self._adhoc_seen[ts] = -1.0 if freeze_now else ok_mono
                        st_i.last_ok_mono, st_i.last_ok_at, st_i.last_error, st_i.sweep_count = ok_mono, asof_str, None, st_i.sweep_count + 1
                    _store.persist_disk_if_due(self, cur, _tc(), force_quotes=freeze_now)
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
                            st_i.last_fail_mono, st_i.last_error, st_i.error_count = done_mono, err_msg, st_i.error_count + 1
                    self._finish_inflight_locked(st_i, ev)

        threading.Thread(target=_worker, name="panel-v2-lq-adhoc", daemon=True).start()
        if wait_s > 0 and ev is not None:
            ev.wait(timeout=min(float(wait_s), MAX_WAIT_S))

    def _commit_records(
        self, *, group: str, today8: str, cur: _dt.datetime, asof_str: str,
        parsed: Sequence[tuple[str, dict[str, Any], float | None]],
    ) -> int:
        t_now = _tc().session_elapsed_seconds(cur)
        with self._lock:
            if self._trade_date != today8:
                self._ensure_day_locked(today8, cur)
            ring_key = group if group in self._rings else None
            ring_snap = list(self._rings[ring_key]) if ring_key else []
            new_frame: dict[str, float] = {}
            for ts_code, rec, tdx_speed in parsed:
                px, prev_rec = rec.get("price"), self._quotes.get(ts_code)
                if ring_key is not None and px and float(px) > 0 and ts_code not in BREADTH_PSEUDO_CODES:
                    new_frame[ts_code] = float(px)
                if ts_code in BREADTH_PSEUDO_CODES:
                    rec["pct_5m"] = rec["pct_5m_source"] = None
                else:
                    use_ring = ring_snap if ring_key is not None else list(self._rings["etfs" if _is_etf_ts(ts_code) else ("indices" if ts_code in CORE_INDICES_TS else "ashares")])
                    p5, p5_src = _compute_pct_5m_from_ring(use_ring, t_now, ts_code, px, tdx_speed)
                    if p5 is None and prev_rec is not None and prev_rec.get("pct_5m") is not None:
                        rec["pct_5m"], rec["pct_5m_source"] = prev_rec["pct_5m"], prev_rec.get("pct_5m_source")
                    else:
                        rec["pct_5m"], rec["pct_5m_source"] = p5, p5_src
                self._quotes[ts_code] = rec
                if group != "adhoc":
                    self._code_group[ts_code] = group
                else:
                    self._code_group.setdefault(ts_code, "indices" if ts_code in CORE_INDICES_TS else ("etfs" if _is_etf_ts(ts_code) else "adhoc"))
            if ring_key is not None and new_frame:
                ring = self._rings[ring_key]
                if ring and abs(t_now - ring[-1][0]) < 5.0:
                    ring[-1] = (t_now, new_frame)
                else:
                    ring.append((t_now, new_frame))
            if parsed:
                self._asof, self._source_tag = asof_str, "live_quotes"
            return len(parsed)

    def _has_group_data_locked(self, grp: str) -> bool:
        return self._groups[grp].sweep_count > 0 or (self._source_tag == "live_quotes:disk" and grp in self._code_group.values())

    def live_snapshot(
        self, codes: Iterable[str] | None = None, *, include_etf: bool = False,
        allow_fetch: bool = True, wait_s: float = 0.0, now: _dt.datetime | None = None,
        for_date: str | None = None,
    ) -> dict[str, Any]:
        tc, cur = _tc(), now or _dt.datetime.now()
        phase, req_d8 = tc.market_phase(cur), tc.normalize_date8(for_date) if for_date else None
        if phase in ("pre_open", "non_trading"):
            return _store.read_disk_for_date(req_d8, phase, codes, include_etf) if req_d8 else {"trade_date": None, "asof": None, "phase": phase, "frozen_close": False, "source": "live_quotes:empty", "count": 0, "quotes": {}}
        today8 = cur.strftime("%Y%m%d")
        if req_d8 and req_d8 != today8:
            return _store.read_disk_for_date(req_d8, phase, codes, include_etf)
        with self._lock:
            self._ensure_day_locked(today8, cur)
        want_list: list[str] | None = None
        if codes is not None:
            items = [codes] if isinstance(codes, str) else codes
            want_list = list(dict.fromkeys(ts for raw in items if (ts := _cli.to_ts_code(str(raw or "")))))

        if allow_fetch:
            now_mono, freeze_now = time.monotonic(), self._is_close_freeze_window(cur)
            if want_list is None:
                targets = ["ashares", "indices", *(["etfs"] if include_etf else [])]
                with self._lock:
                    has_map = {g: self._has_group_data_locked(g) for g in targets}
                _wait_events([ev for g in targets if (ev := self._trigger_group_sweep(g, cur)) is not None and not has_map[g]], wait_s)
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
                        need = [g for g, cond in (("ashares", any(not _is_etf_ts(ts) and ts not in CORE_INDICES_TS for ts in missing)), ("etfs", any(_is_etf_ts(ts) for ts in missing))) if cond]
                        _wait_events([ev for g in need if (ev := self._trigger_group_sweep(g, cur)) is not None], wait_s)
                    else:
                        self._fetch_adhoc_missing(missing, cur, wait_s=wait_s)
                else:
                    touched = {self._code_group.get(ts, "ashares") for ts in want_list}
                    for g in ("indices", "ashares", "etfs"):
                        if g in touched:
                            self._trigger_group_sweep(g, cur)
                    if stale_adhoc:
                        self._fetch_adhoc_missing(stale_adhoc, cur, wait_s=0.0)

        with self._lock:
            if want_list is not None:
                out_q = {ts: dict(rec) for ts in want_list if (rec := self._quotes.get(ts)) is not None}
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
                out_q = {ts: dict(rec) for ts, rec in self._quotes.items() if include_etf or self._code_group.get(ts) != "etfs"}
                frozen = self._groups["ashares"].frozen_close and (not include_etf or self._groups["etfs"].frozen_close)
            return {
                "trade_date": self._trade_date if out_q else today8, "asof": self._asof, "phase": phase,
                "frozen_close": bool(frozen), "source": self._source_tag if out_q else "live_quotes:empty",
                "count": len(out_q), "quotes": out_q,
            }

    def live_quotes_map(self, codes: Iterable[str] | None = None, **kwargs: Any) -> dict[str, dict[str, Any]]:
        return self.live_snapshot(codes, **kwargs)["quotes"]

    def live_quote(self, code: str, **kwargs: Any) -> dict[str, Any] | None:
        kwargs.pop("include_etf", None)
        return self.live_quotes_map([ts], include_etf=True, **kwargs).get(ts) if (ts := _cli.to_ts_code(str(code or ""))) else None

    def live_indices(self, **kwargs: Any) -> dict[str, dict[str, Any]]:
        kwargs.pop("include_etf", None)
        return {ts: {**rec, "last": rec.get("price")} for ts, rec in self.live_quotes_map(list(CORE_INDICES_TS), include_etf=False, **kwargs).items()}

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
        hub, _HUB = _HUB, None
    if hub is not None:
        try:
            hub.stop()
        except Exception:  # noqa: BLE001
            pass
