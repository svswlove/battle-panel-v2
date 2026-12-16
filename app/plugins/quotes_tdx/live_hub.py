# -*- coding: utf-8 -*-
"""统一实时行情中枢（LiveQuoteHub）：限频单飞、收盘定格落盘、5分钟涨速（quotes_tdx）。"""
from __future__ import annotations

from contextlib import suppress
import datetime as _dt, logging, threading, time
from collections import deque
from typing import Any, Callable, Iterable, Sequence

from app.plugins.quotes_tdx import client as _cli, live_fetch as _fetch, live_helpers as LH, live_storage as _store

logger = logging.getLogger("panel_v2.plugin.quotes_tdx.live_hub")
OFFSESSION_TICK_S, LOOP_TICK_S = LH.OFFSESSION_TICK_S, LH.LOOP_TICK_S
_TRADE_CLOCK_OVERRIDE: Any = None
_HUB_LOCK = threading.Lock()
_HUB: "LiveQuoteHub | None" = None

def set_trade_clock(tc: Any) -> None:
    global _TRADE_CLOCK_OVERRIDE
    _TRADE_CLOCK_OVERRIDE = tc

def _tc() -> Any:
    return _TRADE_CLOCK_OVERRIDE if _TRADE_CLOCK_OVERRIDE is not None else (ctx.trade_clock if (ctx := _cli.get_context()) is not None else LH._FallbackTradeClock)

def _wait_events(events: Sequence[threading.Event], wait_s: float) -> None:
    if not events or wait_s <= 0:
        return
    deadline = time.monotonic() + min(float(wait_s), LH.MAX_WAIT_S)
    for ev in events:
        if (rem := deadline - time.monotonic()) <= 0:
            break
        ev.wait(timeout=rem)


class LiveQuoteHub:
    """全进程唯一实时行情缓存中枢（线程安全，限频单飞，盘后定格零轮询）。"""

    def __init__(self) -> None:
        self._lock, self._disk_lock = threading.RLock(), threading.Lock()
        self._trade_date = self._asof = self._etf_universe_date = self._last_disk_save_at = self._last_ring_save_at = self._stop_evt = self._thread = None
        self._source_tag, self._started = "live_quotes:empty", False
        self._quotes, self._code_group, self._adhoc_seen, self._etf_universe = {}, {}, {}, []
        self._last_disk_save_mono = self._last_ring_save_mono = 0.0
        self._rings = {k: deque(maxlen=ml) for k, ml in (("ashares", LH.RING_MAX_FRAMES_STOCK), ("etfs", LH.RING_MAX_FRAMES_STOCK), ("indices", LH.RING_MAX_FRAMES_INDEX))}
        self._groups = {k: LH._GroupState(k, iv) for k, iv in (("ashares", LH.ASHARES_INTERVAL_S), ("etfs", LH.ETFS_INTERVAL_S), ("indices", LH.INDICES_INTERVAL_S), ("adhoc", LH.ADHOC_TTL_S))}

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
            with suppress(Exception):
                th.join(timeout=2.0)

    def _next_loop_wait_s(self, now: _dt.datetime | None = None) -> float:
        cur = now or _dt.datetime.now()
        phase = _tc().market_phase(cur)
        if phase == "non_trading" or (phase == "pre_open" and (cur.hour, cur.minute) < (9, 23)):
            return LH.OFFSESSION_TICK_S
        if phase == "post_close":
            with self._lock:
                if all(self._groups[k].frozen_close for k in ("ashares", "etfs", "indices")):
                    return LH.OFFSESSION_TICK_S
        return LH.LOOP_TICK_S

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
                ash_recent = ash.inflight or (ash.last_ok_mono > 0 and (now_mono - ash.last_ok_mono) < LH.ETF_STAGGER_S)
            if not ash_recent or self._is_close_freeze_window(cur):
                self._trigger_group_sweep("etfs", cur)

    def _ensure_day_locked(self, today8: str, cur: _dt.datetime) -> None:
        if self._trade_date == today8:
            return
        self._trade_date, self._asof, self._source_tag = today8, None, "live_quotes:empty"
        for m in (self._quotes, self._code_group, self._adhoc_seen, *self._rings.values()):
            m.clear()
        for grp in self._groups.values():
            grp.last_ok_mono = grp.last_fail_mono = 0.0
            grp.last_ok_at = grp.last_ok_hm = grp.last_error = None
            grp.frozen_close = False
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
        return (cur.hour, cur.minute, cur.second) >= LH.CLOSE_FREEZE_HMS

    @staticmethod
    def _acquire_inflight_locked(st: LH._GroupState) -> tuple[threading.Event | None, bool]:
        if st.inflight:
            return st.inflight_event, False
        st.inflight, st.inflight_event = True, (ev := threading.Event())
        return ev, True

    @staticmethod
    def _finish_inflight_locked(st: LH._GroupState, ev: threading.Event | None) -> None:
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
            if st is None or st.frozen_close or st.inflight or (st.last_fail_mono > 0 and (now_mono - st.last_fail_mono) < LH.FAIL_BACKOFF_S):
                return False
            if self._is_close_freeze_window(cur):
                return True
            if LH.LUNCH_START_HM <= (cur.hour, cur.minute) <= LH.LUNCH_END_HM:
                return st.last_ok_mono == 0.0 and not (st.last_ok_hm is not None and st.last_ok_hm >= LH.MORNING_CLOSE_HM)
            return tc.in_continuous_session(cur) and (st.last_ok_mono == 0.0 or (now_mono - st.last_ok_mono) >= st.min_interval_s)

    def _trigger_group_sweep(self, group: str, cur: _dt.datetime, *, wait_s: float = 0.0) -> threading.Event | None:
        now_mono = time.monotonic()
        with self._lock:
            if (st := self._groups[group]).frozen_close:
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
            ev.wait(timeout=min(float(wait_s), LH.MAX_WAIT_S))
        return ev

    def sweep_group(self, group: str, now: _dt.datetime | None = None) -> int:
        cur = now or _dt.datetime.now()
        if _tc().market_phase(cur) in ("pre_open", "non_trading"):
            return 0
        with self._lock:
            self._ensure_day_locked(cur.strftime("%Y%m%d"), cur)
            if (st := self._groups.get(group)) is None or st.frozen_close:
                return 0
            ev, is_leader = self._acquire_inflight_locked(st)
        if not is_leader:
            if ev is not None:
                ev.wait(timeout=LH.MAX_WAIT_S)
            return 0
        return self._run_group_sweep(group, cur, ev)

    def _execute_sweep(self, group: str, cur: _dt.datetime, ev: threading.Event | None, fetch_fn: Callable[[], list[Any]], *, picked_ts: Sequence[str] = ()) -> int:
        today8, asof_str = cur.strftime("%Y%m%d"), cur.strftime("%Y-%m-%d %H:%M:%S")
        freeze_this, updated, err_msg = self._is_close_freeze_window(cur), 0, None
        try:
            if parsed := fetch_fn():
                updated = self._commit_records(group=group, today8=today8, cur=cur, asof_str=asof_str, parsed=parsed)
            elif group != "adhoc":
                err_msg = "empty_response"
            if updated > 0:
                ok_mono = time.monotonic()
                with self._lock:
                    st = self._groups[group]
                    for ts in picked_ts:
                        self._adhoc_seen[ts] = -1.0 if freeze_this else ok_mono
                    st.last_ok_mono, st.last_ok_at, st.last_ok_hm = ok_mono, asof_str, (cur.hour, cur.minute)
                    st.last_fail_mono, st.last_error, st.sweep_count = 0.0, None, st.sweep_count + 1
                    if freeze_this and group != "adhoc":
                        st.frozen_close = True
                _store.persist_disk_if_due(self, cur, _tc(), force_quotes=freeze_this)
        except Exception as exc:  # noqa: BLE001
            err_msg = f"{type(exc).__name__}: {exc}"
            logger.warning("LiveQuoteHub %s 采集失败: %s", group, err_msg)
        finally:
            done_mono = time.monotonic()
            with self._lock:
                st = self._groups[group]
                if updated == 0:
                    for ts in picked_ts:
                        self._adhoc_seen[ts] = -1.0 if freeze_this else done_mono
                    if group != "adhoc" or err_msg:
                        st.last_fail_mono, st.last_error, st.error_count = done_mono, err_msg or "no_valid_records", st.error_count + 1
                self._finish_inflight_locked(st, ev)
        return updated

    def _run_group_sweep(self, group: str, cur: _dt.datetime, ev: threading.Event | None) -> int:
        today8, asof_str, phase = cur.strftime("%Y%m%d"), cur.strftime("%Y-%m-%d %H:%M:%S"), _tc().market_phase(cur)
        fetchers = {"ashares": lambda: _fetch.fetch_ashares(asof_str, phase), "etfs": lambda: _fetch.fetch_etfs(self, today8, asof_str, phase), "indices": lambda: _fetch.fetch_indices(asof_str, phase)}
        return self._execute_sweep(group, cur, ev, fetchers.get(group, lambda: []))

    def _fetch_adhoc_missing(self, missing_ts: Sequence[str], cur: _dt.datetime, *, wait_s: float) -> None:
        if (phase := _tc().market_phase(cur)) in ("pre_open", "non_trading"):
            return
        now_mono, freeze_now = time.monotonic(), self._is_close_freeze_window(cur)
        with self._lock:
            st = self._groups["adhoc"]
            if st.last_fail_mono > 0 and (now_mono - st.last_fail_mono) < LH.FAIL_BACKOFF_S:
                return
            pairs = [(g, ts) for ts in missing_ts if not ((freeze_now and (ls := self._adhoc_seen.get(ts, 0.0)) < 0) or (not freeze_now and ls > 0 and (now_mono - ls) < LH.ADHOC_TTL_S)) and (g := _cli.normalize(ts))]
            if not pairs:
                return
            ev, is_leader = self._acquire_inflight_locked(st)
        if is_leader:
            glbs, picked_ts, asof_str = [g for g, _ in pairs], [ts for _, ts in pairs], cur.strftime("%Y-%m-%d %H:%M:%S")
            threading.Thread(
                target=self._execute_sweep,
                args=("adhoc", cur, ev, lambda: _fetch.fetch_snapshots_batched(glbs, asof_str=asof_str, phase=phase, source="eltdx:live_hub")),
                kwargs={"picked_ts": picked_ts}, name="panel-v2-lq-adhoc", daemon=True,
            ).start()
        if wait_s > 0 and ev is not None:
            ev.wait(timeout=min(float(wait_s), LH.MAX_WAIT_S))

    def _commit_records(self, *, group: str, today8: str, cur: _dt.datetime, asof_str: str, parsed: Sequence[tuple[str, dict[str, Any], float | None]]) -> int:
        t_now = _tc().session_elapsed_seconds(cur)
        with self._lock:
            if self._trade_date != today8:
                self._ensure_day_locked(today8, cur)
            ring_key = group if group in self._rings else None
            ring_snap, new_frame = (list(self._rings[ring_key]) if ring_key else []), {}
            for ts_code, rec, tdx_speed in parsed:
                px, prev_rec = rec.get("price"), self._quotes.get(ts_code)
                if ring_key is not None and px and float(px) > 0 and ts_code not in LH.BREADTH_PSEUDO_CODES:
                    new_frame[ts_code] = float(px)
                if ts_code in LH.BREADTH_PSEUDO_CODES:
                    p5 = p5_src = None
                else:
                    use_ring = ring_snap if ring_key is not None else list(self._rings["etfs" if LH._is_etf_ts(ts_code) else ("indices" if ts_code in LH.CORE_INDICES_TS else "ashares")])
                    p5, p5_src = LH._compute_pct_5m_from_ring(use_ring, t_now, ts_code, px, tdx_speed)
                    if p5 is None and prev_rec is not None and prev_rec.get("pct_5m") is not None:
                        p5, p5_src = prev_rec["pct_5m"], prev_rec.get("pct_5m_source")
                rec["pct_5m"], rec["pct_5m_source"] = p5, p5_src
                self._quotes[ts_code] = rec
                if group != "adhoc":
                    self._code_group[ts_code] = group
                else:
                    self._code_group.setdefault(ts_code, "indices" if ts_code in LH.CORE_INDICES_TS else ("etfs" if LH._is_etf_ts(ts_code) else "adhoc"))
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

    def live_snapshot(self, codes: Iterable[str] | None = None, *, include_etf: bool = False, allow_fetch: bool = True, wait_s: float = 0.0, now: _dt.datetime | None = None, for_date: str | None = None) -> dict[str, Any]:
        tc, cur = _tc(), now or _dt.datetime.now()
        phase, req_d8 = tc.market_phase(cur), tc.normalize_date8(for_date) if for_date else None
        if phase in ("pre_open", "non_trading"):
            return _store.read_disk_for_date(req_d8, phase, codes, include_etf) if req_d8 else {"trade_date": None, "asof": None, "phase": phase, "frozen_close": False, "source": "live_quotes:empty", "count": 0, "quotes": {}}
        today8 = cur.strftime("%Y%m%d")
        if req_d8 and req_d8 != today8:
            return _store.read_disk_for_date(req_d8, phase, codes, include_etf)
        with self._lock:
            self._ensure_day_locked(today8, cur)
        want_list = list(dict.fromkeys(ts for raw in ([codes] if isinstance(codes, str) else codes) if (ts := _cli.to_ts_code(str(raw or ""))))) if codes is not None else None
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
                    stale_adhoc = [ts for ts in want_list if ts in self._quotes and self._code_group.get(ts) == "adhoc" and ((freeze_now and self._adhoc_seen.get(ts, 0.0) >= 0) or (not freeze_now and tc.in_continuous_session(cur) and (now_mono - self._adhoc_seen.get(ts, 0.0)) >= LH.ADHOC_TTL_S))]
                if all(ts in LH.CORE_INDICES_TS for ts in want_list):
                    self._trigger_group_sweep("indices", cur, wait_s=(wait_s if missing else 0.0))
                elif missing:
                    if len(missing) > LH.SNAP_BATCH_SIZE * 2:
                        need = [g for g, cond in (("ashares", any(not LH._is_etf_ts(ts) and ts not in LH.CORE_INDICES_TS for ts in missing)), ("etfs", any(LH._is_etf_ts(ts) for ts in missing))) if cond]
                        _wait_events([ev for g in need if (ev := self._trigger_group_sweep(g, cur)) is not None], wait_s)
                    else:
                        self._fetch_adhoc_missing(missing, cur, wait_s=wait_s)
                else:
                    for g in ("indices", "ashares", "etfs"):
                        if g in {self._code_group.get(ts, "ashares") for ts in want_list}:
                            self._trigger_group_sweep(g, cur)
                    if stale_adhoc:
                        self._fetch_adhoc_missing(stale_adhoc, cur, wait_s=0.0)
        with self._lock:
            if want_list is not None:
                out_q = {ts: dict(rec) for ts in want_list if (rec := self._quotes.get(ts)) is not None}
                frozen = False if not want_list else (
                    self._groups["indices"].frozen_close if all(ts in LH.CORE_INDICES_TS for ts in want_list)
                    else (self._groups["etfs"].frozen_close or all(self._adhoc_seen.get(ts, 0.0) < 0 for ts in want_list)) if all(LH._is_etf_ts(ts) for ts in want_list)
                    else bool(out_q) and all((self._groups[grp].frozen_close if (grp := self._code_group.get(ts)) in ("ashares", "etfs", "indices") else self._adhoc_seen.get(ts, 0.0) < 0) for ts in want_list)
                )
            else:
                out_q = {ts: dict(rec) for ts, rec in self._quotes.items() if include_etf or self._code_group.get(ts) != "etfs"}
                frozen = self._groups["ashares"].frozen_close and (not include_etf or self._groups["etfs"].frozen_close)
            return {"trade_date": self._trade_date if out_q else today8, "asof": self._asof, "phase": phase, "frozen_close": bool(frozen), "source": self._source_tag if out_q else "live_quotes:empty", "count": len(out_q), "quotes": out_q}

    def live_quotes_map(self, codes: Iterable[str] | None = None, **kwargs: Any) -> dict[str, dict[str, Any]]:
        return self.live_snapshot(codes, **kwargs)["quotes"]
    def live_quote(self, code: str, **kwargs: Any) -> dict[str, Any] | None:
        kwargs.pop("include_etf", None)
        return self.live_quotes_map([ts], include_etf=True, **kwargs).get(ts) if (ts := _cli.to_ts_code(str(code or ""))) else None
    def live_indices(self, **kwargs: Any) -> dict[str, dict[str, Any]]:
        kwargs.pop("include_etf", None)
        return {ts: {**rec, "last": rec.get("price")} for ts, rec in self.live_quotes_map(list(LH.CORE_INDICES_TS), include_etf=False, **kwargs).items()}
    def status(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        return _store.build_hub_status(self, now or _dt.datetime.now(), _tc(), time.monotonic())
    def reset(self) -> None:
        live_reset()


def get_hub() -> LiveQuoteHub:
    global _HUB
    with _HUB_LOCK:
        _HUB = _HUB or LiveQuoteHub()
        return _HUB

def start_hub() -> LiveQuoteHub:
    (hub := get_hub()).start()
    return hub

def _stop_hub(*, clear: bool = False) -> None:
    global _HUB
    with _HUB_LOCK:
        hub, _HUB = _HUB, (None if clear else _HUB)
    if hub is not None:
        with suppress(Exception):
            hub.stop()

stop_hub = lambda: _stop_hub(clear=False)  # noqa: E731
live_reset = lambda: _stop_hub(clear=True)  # noqa: E731
live_status = lambda now=None: get_hub().status(now=now)  # noqa: E731
