# -*- coding: utf-8 -*-
"""tools/agent_arena/wake_daemon.py · :8819 网关内置盘中哨兵巡检（15s）与陪伴小玩偶快节拍直连守护（1.5s）。"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from tools.agent_arena.companion_harvest import harvest_pending_companion_replies
from tools.agent_arena.hana_wake import (
    auto_bind_calling_session,
    drain_companion_queue,
    probe_bound_sessions_streaming,
)
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.storage import ArenaStorage, now_sh, redact_tokens
from tools.agent_arena.wake_heartbeat import mark_wake_stopped, sync_agent_streaming_heartbeat
from tools.agent_arena.wake_loop import run_once

LOGGER = logging.getLogger("agent_arena.wake_daemon")


def auto_heal_unbound_seats(storage: ArenaStorage, *, finder_fn: Any = None) -> list[dict[str, Any]]:
    """网关启动时对已报到但尚未记录 bound_session 的历史席位（如 cat01）自动扫描匹配专属看盘会话。"""
    healed: list[dict[str, Any]] = []
    find = finder_fn or auto_bind_calling_session
    for seat in storage.list_seats():
        if str(seat.get("status") or "") not in ("ONLINE", "SLEEPING"):
            continue
        cur_bound = seat.get("bound_session")
        if isinstance(cur_bound, dict) and cur_bound.get("session_id") and cur_bound.get("state") == "BOUND":
            continue
        aid = str(seat["agent_id"])
        found = find(aid, str(seat.get("name") or ""))
        if not isinstance(found, dict) or not found.get("session_id"):
            continue

        def _bind(s: dict[str, Any], b: dict[str, Any] = found) -> None:
            s["bound_session"] = b
            s["wake_transport"] = "bound_session"

        storage.mutate_seat(aid, _bind)
        healed.append({"agent_id": aid, "bound_session": found})
    return healed


def run_companion_fast_tick(
    storage: ArenaStorage,
    panel: PanelClient | None = None,
    *,
    hana_home: Any = None,
    http_get: Any = None,
    bound_deliver_fn: Any = None,
) -> dict[str, Any]:
    """1.5s 快节拍：消费一键陪看/战役唤醒队列 + 同步本机绑定 HANA 会话 isStreaming 实时思考态。"""
    if not storage.is_arena_enabled():
        return {"skipped": "arena_disabled", "queue": {"processed": 0, "delivered": [], "busy": [], "failed": []}, "streaming": {}}
    cur_dt = now_sh()
    q_res = drain_companion_queue(
        storage, panel, hana_home=hana_home, bound_deliver_fn=bound_deliver_fn, now_dt=cur_dt,
    )
    stream_map = probe_bound_sessions_streaming(storage.list_seats(), hana_home=hana_home, http_get=http_get)
    just_delivered = set(q_res.get("delivered_agents") or [])
    if stream_map:
        for aid, st in stream_map.items():
            if st.get("session_lost"):
                storage.mutate_seat(
                    aid,
                    lambda s: s.get("bound_session", {}).__setitem__("state", "LOST") if isinstance(s.get("bound_session"), dict) else None,
                )
            elif aid in just_delivered:
                st["is_streaming"] = True
        sync_agent_streaming_heartbeat(storage, stream_map, now_dt=cur_dt)
    harvested = harvest_pending_companion_replies(storage, stream_map, now_dt=cur_dt)
    return {"queue": q_res, "streaming": stream_map, "harvested": harvested}


class EmbeddedWakeDaemon:
    """依附于 :8819 网关进程的轻量后台哨兵：1.5s 快节拍消费陪看队列与思考态，15s 驱动盘中哨兵巡检。"""

    def __init__(
        self,
        storage: ArenaStorage,
        panel_url: str,
        *,
        interval_s: float = 15.0,
        companion_tick_s: float = 1.5,
        mcp_port: int = 8819,
    ) -> None:
        self.storage = storage
        self.panel_url = panel_url
        self.interval_s = max(3.0, float(interval_s))
        self.companion_tick_s = max(0.5, min(float(companion_tick_s), self.interval_s))
        self.mcp_port = int(mcp_port)
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._loop, name="arena-wake-daemon", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = 3.0) -> None:
        self._stop_evt.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout_s)

    def _loop(self) -> None:
        panel = PanelClient(base_url=self.panel_url)
        next_sentinel_mono = 0.0
        try:
            try:
                auto_heal_unbound_seats(self.storage)
            except Exception as exc:  # noqa: BLE001
                LOGGER.debug("auto_heal_unbound_seats skipped: %s", redact_tokens(str(exc)))
            try:
                from tools.agent_arena.skill_sync import sync_all_seats_skills  # noqa: PLC0415
                sync_all_seats_skills(self.storage, http_base=f"http://127.0.0.1:{self.mcp_port}")
            except Exception as exc:  # noqa: BLE001
                LOGGER.debug("sync_all_seats_skills skipped: %s", redact_tokens(str(exc)))

            while not self._stop_evt.is_set():
                now_mono = time.monotonic()
                if now_mono >= next_sentinel_mono:
                    try:
                        run_once(
                            self.storage,
                            panel,
                            mode="embedded_gateway",
                            interval_s=self.interval_s,
                            allow_cli_transport=False,
                        )
                    except Exception as exc:  # noqa: BLE001
                        LOGGER.warning("embedded wake_loop error: %s", redact_tokens(str(exc)))
                    next_sentinel_mono = time.monotonic() + self.interval_s

                try:
                    run_companion_fast_tick(self.storage, panel)
                except Exception as exc:  # noqa: BLE001
                    LOGGER.warning("companion fast tick error: %s", redact_tokens(str(exc)))

                self._stop_evt.wait(self.companion_tick_s)
        finally:
            try:
                mark_wake_stopped(self.storage, now_dt=now_sh())
            except Exception:  # noqa: BLE001
                pass
            panel.close()
