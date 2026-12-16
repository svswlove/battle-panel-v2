# -*- coding: utf-8 -*-
"""统一实时行情中枢 L0 门面（常驻回放硬闸门，实盘委派 `live_quotes.provider` 钩子）。"""
from __future__ import annotations

import datetime as _dt
from typing import Any, Iterable

from app.core import trade_clock
from app.core.quotes_protocol import NULL_LIVE_QUOTES_PROVIDER, resolve_provider


def get_hub() -> Any:
    return resolve_provider("live_quotes.provider", NULL_LIVE_QUOTES_PROVIDER)


def start_hub() -> Any:
    from app.core.contract import get_hook  # noqa: PLC0415

    fn = get_hook("live_quotes.start")
    if callable(fn):
        return fn()
    hub = get_hub()
    hub.start()
    return hub


def stop_hub() -> None:
    from app.core.contract import get_hook  # noqa: PLC0415

    fn = get_hook("live_quotes.stop")
    if callable(fn):
        fn()
        return
    get_hub().stop()


def live_snapshot(
    codes: Iterable[str] | None = None,
    *,
    include_etf: bool = False,
    allow_fetch: bool = True,
    wait_s: float = 0.0,
    now: _dt.datetime | None = None,
    for_date: str | None = None,
) -> dict[str, Any]:
    """统一实时行情快照（回放态常驻硬闸门，绝不触碰任何 provider）。"""
    from app.core import sim_clock as _sc  # noqa: PLC0415

    if _sc.is_replay():
        sim_ctx = _sc.get_sim_context()
        from app.core.contract import get_hook  # noqa: PLC0415

        hook = get_hook("sim.quotes")
        if callable(hook):
            res = hook("live_snapshot", sim_ctx, codes, include_etf=include_etf, for_date=for_date)
            if isinstance(res, dict) and isinstance(res.get("quotes"), dict):
                return res
        cur_sim = now or _sc.effective_now(sim_ctx)
        return {
            "trade_date": sim_ctx.as_of_date or cur_sim.strftime("%Y%m%d"),
            "asof": cur_sim.strftime("%Y-%m-%d %H:%M:%S"),
            "phase": trade_clock.market_phase(cur_sim),
            "frozen_close": False,
            "source": "sim:empty",
            "count": 0,
            "quotes": {},
        }
    return get_hub().live_snapshot(
        codes, include_etf=include_etf, allow_fetch=allow_fetch,
        wait_s=wait_s, now=now, for_date=for_date,
    )


def live_quotes_map(
    codes: Iterable[str] | None = None, *, include_etf: bool = False,
    allow_fetch: bool = True, wait_s: float = 0.0,
    now: _dt.datetime | None = None, for_date: str | None = None,
) -> dict[str, dict[str, Any]]:
    return live_snapshot(
        codes, include_etf=include_etf, allow_fetch=allow_fetch,
        wait_s=wait_s, now=now, for_date=for_date,
    )["quotes"]


def live_quote(
    code: str, *, allow_fetch: bool = True, wait_s: float = 0.0,
    now: _dt.datetime | None = None, for_date: str | None = None,
) -> dict[str, Any] | None:
    from app.core.quotes import to_ts_code  # noqa: PLC0415

    ts = to_ts_code(code)
    if not ts:
        return None
    return live_quotes_map([ts], include_etf=True, allow_fetch=allow_fetch, wait_s=wait_s, now=now, for_date=for_date).get(ts)


def live_indices(
    *, allow_fetch: bool = True, wait_s: float = 0.0,
    now: _dt.datetime | None = None, for_date: str | None = None,
) -> dict[str, dict[str, Any]]:
    from app.core import sim_clock as _sc  # noqa: PLC0415

    if _sc.is_replay():
        qmap = live_quotes_map(
            ["000001.SH", "399001.SZ", "399006.SZ", "000688.SH", "000016.SH",
             "000300.SH", "000905.SH", "000852.SH", "399106.SZ", "399303.SZ",
             "880008.SH", "880005.SH", "880006.SH", "880009.SH"],
            include_etf=False, allow_fetch=allow_fetch, wait_s=wait_s, now=now, for_date=for_date,
        )
        return {ts: {**rec, "last": rec.get("price")} for ts, rec in qmap.items()}
    return get_hub().live_indices(allow_fetch=allow_fetch, wait_s=wait_s, now=now, for_date=for_date)


def live_status(now: _dt.datetime | None = None) -> dict[str, Any]:
    from app.core import sim_clock as _sc  # noqa: PLC0415

    if _sc.is_replay():
        sim_ctx = _sc.get_sim_context()
        cur_sim = now or _sc.effective_now(sim_ctx)
        return {
            "running": False,
            "trade_date": sim_ctx.as_of_date or cur_sim.strftime("%Y%m%d"),
            "asof": cur_sim.strftime("%Y-%m-%d %H:%M:%S"),
            "source": "sim:replay",
            "phase": trade_clock.market_phase(cur_sim),
            "in_continuous_session": trade_clock.in_continuous_session(cur_sim),
            "frozen_close": {"ashares": False, "etfs": False, "indices": False},
            "all_frozen": False,
            "counts": {"total": 0, "ashares": 0, "etfs": 0, "indices": 0, "adhoc": 0},
            "ring_depth": {"ashares": 0, "etfs": 0, "indices": 0},
            "groups": {},
            "disk": {"dir": None, "quotes_file": None, "quotes_exists": False, "last_save_at": None, "last_ring_save_at": None},
        }
    return get_hub().status(now=now)


def live_reset() -> None:
    get_hub().reset()
