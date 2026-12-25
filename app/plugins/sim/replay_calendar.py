# -*- coding: utf-8 -*-
"""app/plugins/sim/replay_calendar.py · 回放真实交易日历门禁、完赛只读锁、预设采样与写实五档合成。"""
from __future__ import annotations

import bisect
import contextlib
import datetime as _dt
import types
from typing import Any, Callable

from app.plugins.sim._helpers import date8_to_iso, norm_date8, open_db as _open_db, parse_hhmm
from app.shared.ashare_matching import price_decimals, round_price, tick_size

__all__ = [
    "ACTIVE_REPLAY_PLUGINS", "DEFAULT_LOCKED_PLUGINS", "ReplayCalendarError", "ReplayFinishedError",
    "classify_date_tier", "get_windows_and_presets", "is_replay_finished", "is_replay_trading_date",
    "list_authoritative_trading_dates", "make_replay_day_checker", "mark_replay_finished",
    "next_replay_trading_date", "resolve_replay_start_date", "synth_depth_record",
]

ACTIVE_REPLAY_PLUGINS: tuple[str, ...] = ("dashboard", "kline", "sector", "amv", "intraday", "thermometer", "watchlist", "review", "news", "alert", "selection", "sim", "paper")
DEFAULT_LOCKED_PLUGINS: list[str] = ["concept", "valuation", "ops", "daxiao"]
TIER_LABELS: dict[str, str] = {"full_fidelity": "满血20日", "campaign_65d": "65日战役", "dojo_2y": "2年道场", "online_eltdx": "在线全历史"}


class ReplayCalendarError(ValueError):
    """非交易日且 strict_date=True（或后续无可用交易日）时抛出的 400 结构化错误。"""

    def __init__(self, message: str, *, error_code: str = "non_trading_day", start_date: str = "", next_trading_day: str | None = None) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.start_date = start_date
        self.next_trading_day = next_trading_day or None
        self.detail_dict: dict[str, Any] = {"error_code": error_code, "message": message, "start_date": start_date, "next_trading_day": self.next_trading_day, "next_trading_day_iso": date8_to_iso(self.next_trading_day) if self.next_trading_day else None}


class ReplayFinishedError(RuntimeError):
    """回放战役已完赛/已 stop 后拒绝一切步进或下单写操作的 409 结构化错误。"""

    def __init__(self, uid: str, message: str = "") -> None:
        self.uid = str(uid or "")
        self.error_code = "campaign_finished"
        msg = message or f"campaign_finished: 回放战役会话 {self.uid} 已完赛/停止（只读封存），禁止继续步进或下单"
        super().__init__(msg)
        self.detail_dict: dict[str, Any] = {"error_code": "campaign_finished", "session_id": self.uid, "message": msg}


def is_replay_finished(state: dict[str, Any] | None) -> bool:
    if not isinstance(state, dict) or state.get("mode") != "tm_campaign":
        return False
    rm = (state.get("meta") or {}).get("replay")
    done_vals = ("finished", "stopped", "completed")
    return bool(
        state.get("finished")
        or str(state.get("status") or "").lower() in done_vals
        or (isinstance(rm, dict) and (rm.get("finished") or str(rm.get("status") or "").lower() in done_vals))
    )


def mark_replay_finished(state: dict[str, Any], finished_at: str) -> bool:
    already = is_replay_finished(state)
    state["finished"], state["status"] = True, "finished"
    state.setdefault("finished_at", finished_at)
    rm = state.setdefault("meta", {}).setdefault("replay", {})
    rm["finished"], rm["status"] = True, "finished"
    rm.setdefault("finished_at", finished_at)
    return not already


def _is_valid_weekday(d8: str) -> bool:
    if len(d8) != 8 or not d8.isdigit():
        return False
    try:
        return _dt.datetime.strptime(d8, "%Y%m%d").date().weekday() < 5
    except ValueError:
        return False


def list_authoritative_trading_dates(md: Any) -> list[str]:
    dates_set: set[str] = set()
    if md is not None and callable(fn := getattr(md, "list_trading_dates", None)):
        with contextlib.suppress(Exception):
            dates_set.update(d for x in (fn() or ()) if (d := norm_date8(x)) and _is_valid_weekday(d))
    if (mc := getattr(md, "mem_cache", None)) is not None and callable(wfn := getattr(mc, "get_workdays", None)):
        with contextlib.suppress(Exception):
            dates_set.update(d for x in (wfn() or ()) if (d := norm_date8(x)) and _is_valid_weekday(d))
    if md is not None and (conn := _open_db(md, "track_pool.db")) is not None:
        with contextlib.suppress(Exception), contextlib.closing(conn):
            max_cur = max(dates_set) if dates_set else ""
            for tbl in ("sentiment", "kline"):
                sql = f"SELECT DISTINCT trade_date FROM {tbl} WHERE trade_date > ? ORDER BY trade_date ASC" if max_cur else f"SELECT DISTINCT trade_date FROM {tbl} ORDER BY trade_date ASC"
                rows = conn.execute(sql, (max_cur,) if max_cur else ()).fetchall()
                dates_set.update(d for (r0,) in rows if (d := norm_date8(r0)) and _is_valid_weekday(d))
                if dates_set and tbl == "sentiment" and not max_cur:
                    max_cur = max(dates_set)
    return sorted(dates_set)


def is_replay_trading_date(md: Any, date8: str, *, cal_dates: list[str] | None = None) -> bool:
    d8 = norm_date8(date8)
    if not _is_valid_weekday(d8):
        return False
    cal = cal_dates if cal_dates is not None else list_authoritative_trading_dates(md)
    if cal:
        idx = bisect.bisect_left(cal, d8)
        return idx < len(cal) and cal[idx] == d8
    ctx = getattr(md, "ctx", None)
    d_obj = _dt.datetime.strptime(d8, "%Y%m%d").date()
    if ctx is not None and callable(fn := getattr(getattr(ctx, "trade_clock", None), "is_trading_day", None)):
        with contextlib.suppress(Exception):
            return bool(fn(d_obj))
    if ctx is not None and callable(cfn := getattr(getattr(ctx, "quotes", None), "call", None)):
        with contextlib.suppress(Exception):
            if (res := cfn("workdays.is_workday", d_obj)) is not None:
                return bool(res)
    return True


def make_replay_day_checker(md: Any) -> Callable[[_dt.date], bool]:
    cal = list_authoritative_trading_dates(md)
    return lambda d: is_replay_trading_date(md, d.strftime("%Y%m%d"), cal_dates=cal)


def next_replay_trading_date(md: Any, cur_date8: str, *, cal_dates: list[str] | None = None) -> str:
    d8 = norm_date8(cur_date8)
    if not d8:
        return ""
    cal = cal_dates if cal_dates is not None else list_authoritative_trading_dates(md)
    if cal:
        idx = bisect.bisect_right(cal, d8)
        if idx < len(cal):
            return cal[idx]
    if md is not None and callable(nfn := getattr(md, "next_trading_date", None)):
        with contextlib.suppress(Exception):
            if (nxt := norm_date8(nfn(d8))) and nxt > d8 and _is_valid_weekday(nxt):
                return nxt
    if not cal and len(d8) == 8 and d8.isdigit():
        with contextlib.suppress(ValueError):
            cur = _dt.datetime.strptime(d8, "%Y%m%d").date() + _dt.timedelta(days=1)
            for _ in range(14):
                cand = cur.strftime("%Y%m%d")
                if is_replay_trading_date(md, cand, cal_dates=cal):
                    return cand
                cur += _dt.timedelta(days=1)
    return ""


def resolve_replay_start_date(md: Any, start_date: str, *, strict_date: bool = False) -> tuple[str, str | None, str]:
    d8 = norm_date8(start_date)
    if not d8:
        raise ValueError(f"非法起始日期: {start_date!r}（需 YYYYMMDD）")
    try:
        _dt.datetime.strptime(d8, "%Y%m%d")
    except ValueError:
        raise ValueError(f"非法起始日期: {start_date!r}（日历不存在该日期）") from None
    cal = list_authoritative_trading_dates(md)
    if is_replay_trading_date(md, d8, cal_dates=cal):
        return d8, None, ""
    nxt = next_replay_trading_date(md, d8, cal_dates=cal)
    orig_iso = date8_to_iso(d8)
    if strict_date:
        hint = f"，下一可用交易日为 {date8_to_iso(nxt)}（{nxt}）" if nxt else "，且后续暂无可用历史交易日"
        raise ReplayCalendarError(f"non_trading_day: 起始日 {orig_iso}（{d8}）为周末或法定休市日{hint}", error_code="non_trading_day", start_date=d8, next_trading_day=nxt or None)
    if not nxt:
        raise ReplayCalendarError(f"non_trading_day: 起始日 {orig_iso}（{d8}）为非交易日，且后续无可用历史交易日", error_code="no_next_trading_day", start_date=d8, next_trading_day=None)
    return nxt, d8, f"原起始日 {orig_iso} 为休市日，已自动对齐至下一交易日 {date8_to_iso(nxt)}"


def _in_win(d8: str, win: dict[str, Any]) -> bool:
    return bool(win.get("available") and win.get("start") and win.get("end") and win["start"] <= d8 <= win["end"])


def classify_date_tier(date8: str, windows: dict[str, Any]) -> tuple[str, str, bool, bool]:
    d8, src = norm_date8(date8), windows.get("sources") or {}
    has_news, has_rev = _in_win(d8, src.get("news") or {}), _in_win(d8, src.get("daily_review") or {})
    if _in_win(d8, windows.get("full_fidelity") or {}):
        return "full_fidelity", TIER_LABELS["full_fidelity"], True, True
    if _in_win(d8, windows.get("campaign_65d") or {}):
        return "campaign_65d", TIER_LABELS["campaign_65d"], has_news, True
    if _in_win(d8, windows.get("dojo_2y") or {}):
        return "dojo_2y", TIER_LABELS["dojo_2y"], has_news, has_rev
    tier = "online_eltdx" if (windows.get("online_eltdx") or {}).get("available") else "dojo_2y"
    return tier, TIER_LABELS[tier], has_news, has_rev


def get_windows_and_presets(md: Any) -> dict[str, Any]:
    windows = md.detect_data_windows()
    ff, c65, d2y = windows.get("full_fidelity") or {}, windows.get("campaign_65d") or {}, windows.get("dojo_2y") or {}
    all_dates = list_authoritative_trading_dates(md)
    trading_set = set(all_dates)
    sent_by_date, amv_chg = {}, []
    if (conn_tp := _open_db(md, "track_pool.db")) is not None:
        with contextlib.suppress(Exception), contextlib.closing(conn_tp):
            cur = conn_tp.execute("SELECT trade_date, stage, zt_total, dt_total, height, up_cnt, down_cnt FROM sentiment WHERE ts='close' ORDER BY trade_date DESC LIMIT 200")
            cols = [d[0] for d in (cur.description or [])]
            for row in cur.fetchall():
                rec = dict(zip(cols, row))
                if (d8 := norm_date8(rec.get("trade_date"))) and d8 in trading_set:
                    sent_by_date[d8] = rec
    if (conn_amv := _open_db(md, "amv_board.db")) is not None:
        with contextlib.suppress(Exception), contextlib.closing(conn_amv):
            rows = list(reversed(conn_amv.execute("SELECT date, total FROM daily_total ORDER BY date DESC LIMIT 120").fetchall()))
            amv_chg = [(d_cur, (float(rows[i][1] or 0.0) / pv - 1.0) * 100.0) for i in range(1, len(rows)) if (pv := float(rows[i - 1][1] or 0.0)) > 0 and (d_cur := norm_date8(rows[i][0])) in trading_set]
    presets: list[dict[str, Any]] = []
    used_dates: set[str] = set()

    def _add(pid: str, title: str, subtitle: str, d8: str, days: int, tags: list[str]) -> None:
        if not (d8 := norm_date8(d8)) or d8 in used_dates or (trading_set and d8 not in trading_set) or not _is_valid_weekday(d8):
            return
        tier, tlabel, has_news, has_rev = classify_date_tier(d8, windows)
        srow = sent_by_date.get(d8) or {}
        used_dates.add(d8)
        presets.append({"id": pid, "title": title, "subtitle": subtitle, "start_date": d8, "start_date_iso": date8_to_iso(d8), "campaign_days": days, "data_tier": tier, "tier_label": tlabel, "tags": tags, "sentiment_stage": str(srow.get("stage") or ""), "zt_total": srow.get("zt_total"), "dt_total": srow.get("dt_total"), "has_news": has_news, "has_review": has_rev})

    if ff.get("available") and (ff_dates := [d for d in all_dates if ff["start"] <= d <= ff["end"]]):
        idx_r = max(0, len(ff_dates) - 5)
        _add("ff_recent_5d", "满血近端五日战役", "全要素 20 日窗口内（含时间戳快讯 + 日复盘 + 1m/5m），沉浸式连续 5 日实战推演。", ff_dates[idx_r], min(5, max(1, len(ff_dates) - idx_r)), ["满血20日", "含快讯", "综合实战"])
        if ff_sents := [(d, sent_by_date[d]) for d in ff_dates if d in sent_by_date]:
            hi_zt, lo_zt = max(ff_sents, key=lambda x: float(x[1].get("zt_total") or 0.0)), min(ff_sents, key=lambda x: float(x[1].get("zt_total") or 999.0))
            _add("ff_climax_turn", "近端高潮分歧转折", f"涨停 {int(hi_zt[1].get('zt_total') or 0)} 家高潮窗口切入，考验高位兑现与分歧承接。", hi_zt[0], 5, ["满血20日", "高潮分歧"])
            _add("ff_ice_rebound", "近端冰点情绪修复", f"涨停仅 {int(lo_zt[1].get('zt_total') or 0)} 家低位切入，考验恐慌控仓与次日反核节奏。", lo_zt[0], 5, ["满血20日", "冰点反核"])
    scope = c65 if c65.get("available") else (d2y if d2y.get("available") else {})
    if (scope_lo := scope.get("start")) and (scope_hi := scope.get("end")):
        if scoped_amv := [(d, chg) for d, chg in amv_chg if scope_lo <= d <= scope_hi]:
            big_drop, big_surge = min(scoped_amv, key=lambda x: x[1]), max(scoped_amv, key=lambda x: x[1])
            _add("c65_amv_shock", "活跃市值剧震逃生战", f"全市场 AMV 单日异动 {big_drop[1]:+.2f}%，检验三道门风控与次日修复应对。", big_drop[0], 5, ["65日战役", "AMV剧震", "风控"])
            _add("c65_amv_surge", "主线放量进攻战", f"全市场 AMV 单日拉升 {big_surge[1]:+.2f}%，检验主线启动追击与持仓格局。", big_surge[0], 5, ["65日战役", "放量进攻"])
        if len(presets) < 6 and (scoped_s := [(d, s) for d, s in sent_by_date.items() if scope_lo <= d <= scope_hi]):
            peak_dt = max(scoped_s, key=lambda x: float(x[1].get("dt_total") or 0.0))
            _add("c65_panic_peak", "跌停潮退潮防御战", f"跌停 {int(peak_dt[1].get('dt_total') or 0)} 家极端退潮窗口，主练空仓克制与冰点抄底。", peak_dt[0], 5, ["65日战役", "退潮防御"])
    if not presets and all_dates:
        for i, d8 in enumerate((all_dates[-10:] if len(all_dates) > 10 else all_dates)[:4]):
            _add(f"auto_day_{i + 1}", f"历史战役 {date8_to_iso(d8)}", "基于历史 1m/日线行情的多日连续推演。", d8, min(5, max(1, len(all_dates) - all_dates.index(d8))), ["历史回放"])
    return {"windows": windows, "presets": presets[:6], "active_plugins": list(ACTIVE_REPLAY_PLUGINS), "locked_plugins": list(DEFAULT_LOCKED_PLUGINS)}


def synth_depth_record(ts_code: str, pack: dict[str, Any], *, hms: str | None = None, is_trading_day: bool = True) -> Any | None:
    if not isinstance(pack, dict) or (last := pack.get("last_price")) is None or float(last) <= 0:
        return None
    px, pre = float(last), float(pack.get("prev_close") or last)
    as_of_d8 = norm_date8(pack.get("as_of_date"))
    raw_tbar = pack.get("today_bar")
    tbar = raw_tbar if (isinstance(raw_tbar, dict) and (not as_of_d8 or norm_date8(raw_tbar.get("trade_date")) == as_of_d8)) else {}
    intra = [b for b in (pack.get("intraday_bars") or ()) if isinstance(b, dict)]
    hm = parse_hhmm(hms if hms is not None else (pack.get("as_of_time") or "15:00"))
    vol_lots = int(round(float(tbar.get("vol_lots") or (float(tbar.get("volume") or 0.0) / 100.0)))) if tbar else 0
    tk, dec = tick_size(ts_code), price_decimals(ts_code)
    has_today_trade = bool(is_trading_day and hm >= 925 and tbar and not tbar.get("intraday_unavailable") and not pack.get("intraday_unavailable") and vol_lots > 0)
    if not has_today_trade:
        reason = "non_trading_day" if not is_trading_day else ("pre_open_no_trade" if hm < 925 else ("open_auction_unmatched" if hm < 930 else "no_intraday_trade"))
        return types.SimpleNamespace(
            last_price=round(px, dec), last_close_price=round(pre, dec), pre_close_price=round(pre, dec),
            open_price=None, high_price=None, low_price=None, total_hand=0, current_hand=0,
            outer_disc=0, inside_dish=0, update_time_raw=hm * 100, buy_levels=[], sell_levels=[],
            fresh=False, stale_reason=reason,
        )
    o, h, l = float(tbar.get("open") or px), float(tbar.get("high") or px), float(tbar.get("low") or px)
    lim_up, lim_dn, eps = pack.get("limit_up"), pack.get("limit_down"), tk * 0.5
    sealed_up = bool(lim_up is not None and px >= float(lim_up) - eps and (l >= float(lim_up) - eps or (intra and float(intra[-1].get("low") or px) >= float(lim_up) - eps)))
    sealed_dn = bool(lim_dn is not None and px <= float(lim_dn) + eps and (h <= float(lim_dn) + eps or (intra and float(intra[-1].get("high") or px) <= float(lim_dn) + eps)))
    last_bar_lots = max(1, int(round(float(intra[-1].get("vol_lots") or (float(intra[-1].get("volume") or 0.0) / 100.0))))) if intra else max(1, int(round(vol_lots / 240.0)))
    cur_hand = min(vol_lots, max(1, int(round(last_bar_lots * 0.25))))
    if intra:
        up_lots = sum(float(b.get("vol_lots") or 0.0) * (0.72 if float(b.get("close") or 0.0) > float(b.get("open") or 0.0) else (0.28 if float(b.get("close") or 0.0) < float(b.get("open") or 0.0) else 0.5)) for b in intra)
        outer = max(0, min(vol_lots, int(round(up_lots))))
    else:
        outer = int(round(vol_lots * (0.62 if px > o else (0.38 if px < o else 0.5))))
    base_vol = max(10, min(80000, int(round(last_bar_lots * 0.4 + vol_lots * 0.004))))
    seal_vol = max(base_vol * 6, int(round(vol_lots * 0.08)), 500)
    w_curve = (1.0, 1.35, 1.65, 1.4, 1.15)
    buy_levels = [] if sealed_dn else [
        types.SimpleNamespace(price=bp, volume=(seal_vol if (sealed_up and i == 0) else max(1, int(round(base_vol * w_curve[i])))))
        for i in range(5) if not (lim_dn is not None and (bp := round_price(max(tk, px - i * tk), ts_code, decimals=dec)) < float(lim_dn) - eps)
    ]
    sell_levels = [] if sealed_up else [
        types.SimpleNamespace(price=sp, volume=(seal_vol if (sealed_dn and i == 0) else max(1, int(round(base_vol * w_curve[i])))))
        for i in range(5) if not (lim_up is not None and (sp := round_price(px + (i + 1) * tk, ts_code, decimals=dec)) > float(lim_up) + eps)
    ]
    return types.SimpleNamespace(
        last_price=round(px, dec), last_close_price=round(pre, dec), pre_close_price=round(pre, dec),
        open_price=round(o, dec), high_price=round(h, dec), low_price=round(l, dec),
        total_hand=vol_lots, current_hand=cur_hand, outer_disc=outer, inside_dish=max(0, vol_lots - outer),
        update_time_raw=hm * 100, buy_levels=buy_levels, sell_levels=sell_levels,
        fresh=True, stale_reason="",
    )
