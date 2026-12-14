# -*- coding: utf-8 -*-
"""交易日时钟门面：交易日判定 / 期望数据日 / 盘后窗口。

为什么要有这一层（2026-11-07）：
    「盘后直接用算好的数据」需要知道两件事——**今天是交易日吗**、**现在该显示哪一天的数据**。
    此前 compat / compat_kline / kline 三个插件各写了一份 `hm >= 16*60+10` 的时钟，
    只看周末、不判节假日，而且三处各改一次容易漂。这里收成唯一入口。

唯一源：`engine/common/trading_calendar.py`（懒引入；不可用 → 工作日兜底并标 degraded）。
    日历不可用时**不猜节假日**：工作日一律当交易日，宁可多算一次，也不把该更新的数据当休市跳过。

边界：
    · 本模块只回答「时间上该看哪一天」，**不判断数据是否真的到了**——
      数据就绪由后台看板（`data/panel/ops_status.json`）与源库 mtime 判断（见 core.prewarm）。
    · `postclose()` 只是保守兜底（16:40 = 收盘链 READY_DEADLINE）；有看板信号时优先用看板。
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import re
import sys
import threading
from pathlib import Path
from typing import Any, Optional

from app.core import paths

# 盘后保守兜底钟点：链在 16:10 启动、16:21 才写完主库（11-06 实测），16:40 是链的 READY_DEADLINE。
POSTCLOSE_HHMM = (16, 40)

_CAL_LOCK = threading.Lock()
_CAL: dict[str, Any] = {"tried": False, "mod": None, "error": None}
_DEGRADED: dict[str, Any] = {"active": False, "reason": None}


@contextlib.contextmanager
def _engine_on_path():
    """临时把 `<WS>/engine` 放进 sys.path，退出时只删本次新增的条目（同 amvlive 手法）。"""
    engine = str(Path(paths.WS) / "engine")
    with _CAL_LOCK:
        inserted = engine not in sys.path
        if inserted:
            sys.path.append(engine)
        try:
            yield
        finally:
            if inserted:
                with contextlib.suppress(ValueError):
                    sys.path.remove(engine)


def _calendar_module():
    """懒加载交易日历模块；失败返回 None（不抛，调用方兜底）。"""
    if _CAL["tried"]:
        return _CAL["mod"]
    with _CAL_LOCK:
        if _CAL["tried"]:
            return _CAL["mod"]
        _CAL["tried"] = True
        try:
            engine = str(Path(paths.WS) / "engine")
            inserted = engine not in sys.path
            if inserted:
                sys.path.append(engine)
            try:
                import common.trading_calendar as tc  # noqa: PLC0415 - 懒引入，避免启动期依赖
                _CAL["mod"] = tc
            finally:
                if inserted:
                    with contextlib.suppress(ValueError):
                        sys.path.remove(engine)
        except Exception as exc:  # noqa: BLE001 - 日历缺失不拖垮面板
            _CAL["error"] = "%s: %s" % (type(exc).__name__, exc)
    return _CAL["mod"]


def _mark_degraded(reason: str) -> None:
    _DEGRADED["active"] = True
    _DEGRADED["reason"] = reason


def degraded() -> dict[str, Any]:
    """当前是否在用工作日兜底（给 /health 或页面标注用）。"""
    return dict(_DEGRADED)


def _effective_now() -> _dt.datetime:
    """默认时钟入口：实盘态 100% 等价于 `datetime.now()`；回放态读 `sim_clock.effective_now()`。"""
    from app.core import sim_clock as _sc  # noqa: PLC0415

    return _sc.effective_now()


def _to_date(d: Any) -> _dt.date:
    if d is None:
        return _effective_now().date()
    if isinstance(d, _dt.datetime):
        return d.date()
    if isinstance(d, _dt.date):
        return d
    s = str(d).strip()
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return _dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError("无法解析日期: %r" % (d,))


def is_trading_day(d: Any = None) -> bool:
    """是否交易日。日历不可用 → 工作日兜底（周一~五 True）并标 degraded。"""
    day = _to_date(d)
    if day.weekday() >= 5:
        return False
    tc = _calendar_module()
    if tc is None:
        _mark_degraded("trading_calendar 不可用，按工作日兜底：%s" % (_CAL["error"],))
        return True
    try:
        return bool(tc.is_trading_day(day))
    except Exception as exc:  # noqa: BLE001 - 日历故障不改变结论方向
        _mark_degraded("is_trading_day(%s) 抛错，按工作日兜底：%s: %s"
                       % (day, type(exc).__name__, exc))
        return True


def _weekday_before(day: _dt.date) -> _dt.date:
    x = day - _dt.timedelta(days=1)
    while x.weekday() >= 5:
        x -= _dt.timedelta(days=1)
    return x


def prev_trading_date(day: Any = None) -> _dt.date:
    """day 之前最近的交易日（不含 day 本身）。"""
    d = _to_date(day)
    tc = _calendar_module()
    if tc is not None:
        try:
            ds = tc.get_trading_dates((d - _dt.timedelta(days=45)).isoformat(),
                                      (d - _dt.timedelta(days=1)).isoformat())
            if ds:
                return _dt.datetime.strptime(ds[-1], "%Y-%m-%d").date()
        except Exception as exc:  # noqa: BLE001
            _mark_degraded("get_trading_dates 失败，按工作日兜底：%s: %s" % (type(exc).__name__, exc))
    return _weekday_before(d)


def latest_trading_date(day: Any = None) -> _dt.date:
    """day 当天或之前最近的交易日（day 是交易日就返回 day）。"""
    d = _to_date(day)
    return d if is_trading_day(d) else prev_trading_date(d)


def expected_data_date8(now: Optional[_dt.datetime] = None) -> str:
    """当前「应该看到」的数据日（YYYYMMDD），不是文件时间。

    · 交易日 15:00 后 → 当天（收盘了，数据日就是今天；是否已写入由调用方/看板再校验）
    · 交易日 15:00 前 → 上一交易日
    · 非交易日 → 最近交易日
    """
    cur = now or _effective_now()
    d = cur.date()
    if is_trading_day(d):
        if (cur.hour, cur.minute) >= (15, 0):
            return d.strftime("%Y%m%d")
        return prev_trading_date(d).strftime("%Y%m%d")
    return latest_trading_date(d).strftime("%Y%m%d")


MMDD_CUTOFF_HOUR = 9


def selection_date8(now: Optional[_dt.datetime] = None) -> str:
    """每日选股分组归属交易日（YYYYMMDD，统一 09:00 切日口径）。

    · 交易日 >= 09:00 → 当日
    · 交易日 < 09:00 → 上一交易日（如周一 08:00 归属上周五）
    · 非交易日（周末/节假日）→ 最近一个交易日
    """
    cur = now or _effective_now()
    d = cur.date()
    if is_trading_day(d):
        if cur.hour >= MMDD_CUTOFF_HOUR:
            return d.strftime("%Y%m%d")
        return prev_trading_date(d).strftime("%Y%m%d")
    return latest_trading_date(d).strftime("%Y%m%d")


def selection_mmdd(now: Optional[_dt.datetime] = None) -> str:
    """每日选股分组归属 4 位日期 MMDD（基于 `selection_date8` 09:00 切日口径）。"""
    return selection_date8(now)[4:8]


def postclose(now: Optional[_dt.datetime] = None) -> bool:
    """数据固定窗口（保守兜底）：非交易日，或交易日 >= 16:40。

    只用于「允许把结果落盘/直读」的保守判定；精确就绪请看板（ops_status.json）。
    """
    cur = now or _effective_now()
    d = cur.date()
    if not is_trading_day(d):
        return True
    return (cur.hour, cur.minute) >= POSTCLOSE_HHMM


_DATE8_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})(?:\b|T|\s|$)")


def normalize_date8(value: Any) -> Optional[str]:
    """提取合法 8 位日期 `YYYYMMDD`（支持 date / datetime / '2026-12-10' / '20261210'），非法返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, _dt.datetime):
        return value.strftime("%Y%m%d")
    if isinstance(value, _dt.date):
        return value.strftime("%Y%m%d")
    raw = str(value).strip()
    if not raw:
        return None
    m = _DATE8_RE.match(raw)
    if not m:
        return None
    d8 = "".join(m.groups())
    try:
        _dt.datetime.strptime(d8, "%Y%m%d")
    except ValueError:
        return None
    return d8


def market_phase(now: Optional[_dt.datetime] = None) -> str:
    """市场时段：`non_trading` / `pre_open` (<09:25) / `intraday` (09:25–14:59) / `post_close` (>=15:00)。"""
    cur = now or _effective_now()
    if not is_trading_day(cur.date()):
        return "non_trading"
    hm = (cur.hour, cur.minute)
    if hm < (9, 25):
        return "pre_open"
    if hm < (15, 0):
        return "intraday"
    return "post_close"


def in_continuous_session(now: Optional[_dt.datetime] = None) -> bool:
    """是否处于连续行情采集窗（交易日 09:25–11:32 或 12:58–15:02）。"""
    cur = now or _effective_now()
    if not is_trading_day(cur.date()):
        return False
    hm = (cur.hour, cur.minute)
    return ((9, 25) <= hm <= (11, 32)) or ((12, 58) <= hm <= (15, 2))


def should_overlay_live(
    solidified_date: Any,
    now: Optional[_dt.datetime] = None,
) -> tuple[bool, str]:
    """判定某固化产物的日期在当前时刻是否应叠加实时/收盘定格行情。

    返回 `(use_live, phase_label)`：
      · `non_trading`           -> `(False, "non_trading")`
      · `pre_open`              -> `(False, "pre_open")`
      · 固化日 >= 今日          -> `(False, "post_close_solidified")`
      · `intraday` 且未固化     -> `(True, "intraday")`
      · `post_close` 且未固化   -> `(True, "post_close_transition")`
    """
    cur = now or _effective_now()
    phase = market_phase(cur)
    if phase == "non_trading":
        return False, "non_trading"
    if phase == "pre_open":
        return False, "pre_open"
    today8 = cur.strftime("%Y%m%d")
    sol8 = normalize_date8(solidified_date)
    if sol8 is not None and sol8 >= today8:
        return False, "post_close_solidified"
    if phase == "intraday":
        return True, "intraday"
    return True, "post_close_transition"


def session_elapsed_seconds(now: Optional[_dt.datetime] = None) -> float:
    """距 09:30 开盘的连续交易秒数（午休 11:30–13:00 折叠为 7200.0；<09:30 归 0.0；>=15:00 封顶 14400.0）。"""
    cur = now or _effective_now()
    sec = cur.hour * 3600.0 + cur.minute * 60.0 + cur.second + cur.microsecond / 1_000_000.0
    t_open = 9 * 3600.0 + 30 * 60.0
    t_noon_start = 11 * 3600.0 + 30 * 60.0
    t_noon_end = 13 * 3600.0
    t_close = 15 * 3600.0
    if sec <= t_open:
        return 0.0
    if sec <= t_noon_start:
        return sec - t_open
    if sec <= t_noon_end:
        return 7200.0
    if sec < t_close:
        return 7200.0 + (sec - t_noon_end)
    return 14400.0


def status(now: Optional[_dt.datetime] = None) -> dict[str, Any]:
    """一处汇总：给 /health、页面标注、预热器共用。"""
    cur = now or _effective_now()
    return {
        "now": cur.strftime("%Y-%m-%d %H:%M:%S"),
        "today": cur.strftime("%Y%m%d"),
        "is_trading_day": is_trading_day(cur.date()),
        "market_phase": market_phase(cur),
        "expected_data_date": expected_data_date8(cur),
        "postclose": postclose(cur),
        "postclose_hhmm": "%02d:%02d" % POSTCLOSE_HHMM,
        "degraded": degraded(),
    }
