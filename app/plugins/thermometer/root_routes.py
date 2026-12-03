"""thermometer 插件根路径兼容路由（/breadth_880.json 与 /temperature_latest.json，批 4 由 compat_sector 并入）。

数据只经 `ctx.quotes` / `ctx.trade_clock` / `ctx.cache_read` / `ctx.cache_write` 取得；
本文件不直连数据库、不发 HTTP、不写生产文件。
"""

from __future__ import annotations

import copy
import datetime as _dt
import math
from typing import Any, Dict, List, Optional

from fastapi import APIRouter

# 880005/880006 日线「末根距今 ≤ N 自然日」才算新鲜（旧 server.py:107 BREADTH_880_STALE_DAYS）
BREADTH_880_STALE_DAYS = 30

def _finite(value: Any) -> bool:
    """旧 server.py `_finite` 同口径：None / nan / inf 一律 False。"""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(f)

# ---------------------------------------------------------------- /breadth_880.json

# 盘后落盘（2026-11-07）：涨跌家数每次现取两块快照 + 两条日线，重启后首屏要重拉。
# 收盘后数据固定 → 落盘；失效 = 数据日 ≠ 当前应有交易日（`trade_clock.expected_data_date8`）。
# 三道铁律：空/降级不写｜失败不写｜数据日不符当 miss。路径归 core，本文件不碰文件系统。
BREADTH_DISK_NAME = "breadth_880"


def _is_postclose(ctx: Any) -> bool:
    """收盘后（数据固定）时段。唯一口径 = core `trade_clock.postclose()`。

    门面缺失/抛错 → False：宁可现拉，不拿旧值当固定值。
    """
    try:
        return bool(ctx.trade_clock.postclose())
    except Exception:  # noqa: BLE001 - 未注入/日历故障一律按“未就绪”
        return False


def _expected_date8(ctx: Any) -> str:
    """当前「应该看到」的数据日（YYYYMMDD）；门面不可用 → 空串（不读不写盘）。"""
    try:
        return str(ctx.trade_clock.expected_data_date8() or "")
    except Exception:  # noqa: BLE001
        return ""


def _breadth_ready(today: Any) -> bool:
    """涨跌家数关键字段齐且非空才算有数据（空/降级不得落盘，也不得命中）。

    total 一起要求：flat = total − up − down，缺 total 的 flat 也是推导值。
    """
    if not isinstance(today, dict):
        return False
    return all(_finite(today.get(k)) for k in
               ("up", "down", "total", "limit_up", "limit_down"))


def _breadth_disk_get(ctx: Any, date8: str) -> Optional[Dict[str, Any]]:
    """盘后读盘：数据日必须等于应有交易日，payload 关键字段必须齐。不符 → None（现算）。"""
    if not date8:
        return None
    try:
        doc = ctx.cache_read(BREADTH_DISK_NAME)
    except Exception:  # noqa: BLE001 - 首次/未声明/损坏 → 现算
        return None
    if not isinstance(doc, dict) or str(doc.get("date") or "") != date8:
        return None
    today, prev = doc.get("today"), doc.get("prev")
    if not _breadth_ready(today) or not isinstance(prev, dict):
        return None
    return {"today": copy.deepcopy(today), "prev": copy.deepcopy(prev)}


def _breadth_disk_put(ctx: Any, date8: str, body: Dict[str, Any]) -> None:
    """盘后写盘：只在数据日 == 应有交易日、且涨跌家数有效时写（空/降级不写）。"""
    if not date8 or not _breadth_ready(body.get("today")):
        return
    try:
        ctx.cache_write(BREADTH_DISK_NAME, {"date": date8,
                                           "today": body["today"], "prev": body["prev"]})
    except Exception:  # noqa: BLE001 - 写失败只是下次多拉一次，不影响响应
        pass


def _snapshot_880(ctx: Any, code: str) -> Optional[tuple]:
    """880005/880006 快照 → (last, open, high, amount) 或 None（不可达/字段缺失）。

    旧 server.py `_eltdx_880_snapshot` 同口径，但连接改走 `ctx.quotes` 门面（禁自连行情源）。
    880005：last=涨, open=跌, high=总数, amount=成交额（元）；880006：last=涨停, open=跌停。
    """
    try:
        res = ctx.quotes.call("quotes.get_snapshots", ["sh" + code])
        # `quotes.get_snapshots` 返回快照列表（旧端同：`snaps[0]`）；
        # 兼容未来返回分页对象（有 .records / .snapshots）的形态。
        if isinstance(res, (list, tuple)):
            recs = list(res)
        else:
            recs = list(getattr(res, "snapshots", None) or getattr(res, "records", None) or ())
        snap = recs[0] if recs else None
        if snap is None:
            return None
        last = getattr(snap, "last_price", None)
        open_ = getattr(snap, "open_price", None)
        high = getattr(snap, "high_price", None)
        amount = getattr(snap, "amount", None)
        if not _finite(last) or not _finite(open_):
            return None
        return (int(round(float(last))), int(round(float(open_))),
                int(round(float(high))) if _finite(high) else None,
                float(amount) if _finite(amount) else None)
    except Exception:  # noqa: BLE001 - 行情源不可用一律降级为 None
        return None


def _count_880(value: Any) -> Optional[int]:
    """家数值归一为 int（行情门面给 float；旧端从 .day 整数 //100 得 int）。"""
    return int(round(float(value))) if _finite(value) else None


def _day_880(ctx: Any, code: str, count: int = 6) -> List[tuple]:
    """880005/880006 日线 → [(YYYYMMDD:int, open, high, close, amount)]（升序）。

    旧端 `_read_880_day`（`engine/server.py:899-919`）直读 vipdoc `sh{code}.day` 二进制
    （32B/条，`struct.unpack('<IIIIIfII')`）。插件不得直读二进制文件、vipdoc 不在任何白名单，
    改走 `ctx.quotes.daily_bars`（`app/core/quotes.py:262`，同一份通达信日线，价格已 /100）。
    因此本函数得到的 o/h/c **不再** //100（旧端 `.day` 里存的是 ×100 的整数）。
    不可用 → []（调用方按「昨日不可得」降级，不编造）。
    """
    try:
        bars = ctx.quotes.daily_bars("sh" + code, count=count)
    except Exception:  # noqa: BLE001 - 行情源不可用 / 未注入 → 空表
        return []
    out: List[tuple] = []
    for bar in bars or []:
        t = getattr(bar, "time", None)
        if not hasattr(t, "strftime"):
            continue
        try:
            d = int(t.strftime("%Y%m%d"))
        except (TypeError, ValueError):
            continue
        out.append((d, getattr(bar, "open", None), getattr(bar, "high", None),
                    getattr(bar, "close", None), getattr(bar, "amount", None)))
    out.sort(key=lambda r: r[0])
    return out


def _prev_880(ctx: Any, today8: str) -> Dict[str, Any]:
    """昨日条（旧 8800 `_breadth_880_prev`，`engine/server.py:935-977` 逐条照搬语义）。

    旧端：880005 的 `.day` 里 up=close、down=open、total=high（×100）；880006 里
    limit_up=close、limit_down=open；末根距今 > `BREADTH_880_STALE_DAYS` 视为客户端停旧 → 不取。
    改源后数值不再 //100（见 `_day_880`）。结构与旧端逐键一致：**prev 无 `total` 键**。

    **锚 = 快照交易日，不是自然日（2026-10-24 修 R124 P1）**：非交易日（周末/节假日）里
    880005/880006 快照返回的是最近一个交易日的收盘值，远端日线末根也正是那一根。旧实现拿
    「自然日 today」当锚 → 末根（= 快照当日）满足 `< today`，被当成昨日，prev 与 today 全等。
    改法：锚取「日线末根日期」（= 快照所代表的交易日，且不超过自然日），再取严格早于它的一根；
    只有一根（或没有更早的）→ prev 全 null，宁可缺也不冒充。
    """
    prev: Dict[str, Any] = {"date": None, "up": None, "down": None, "flat": None,
                            "limit_up": None, "limit_down": None, "amount": None}
    try:
        t_int = int(today8)
        today = _dt.datetime.strptime(today8, "%Y%m%d")
    except (TypeError, ValueError):
        return prev

    rows5 = _day_880(ctx, "880005")
    rows6 = _day_880(ctx, "880006")
    anchor = 0
    for rows in (rows5, rows6):
        if rows:
            anchor = max(anchor, min(int(rows[-1][0]), t_int))
    if not anchor:                     # 两源都没有日线 → 昨日不可得
        return prev

    def _pick(rows: List[tuple]) -> Optional[tuple]:
        if not rows:
            return None
        try:
            gap = (today - _dt.datetime.strptime(str(rows[-1][0]), "%Y%m%d")).days
        except ValueError:
            return None
        if gap > BREADTH_880_STALE_DAYS:   # 防旧文件冒充昨日
            return None
        for row in reversed(rows):
            if row[0] < anchor:            # 严格早于快照交易日（末根 = 快照当日，必须跳过）
                return row
        return None

    r5 = _pick(rows5)
    r6 = _pick(rows6)
    if r5 is not None:
        d, open_, high, close, amount = r5
        up, down, total = _count_880(close), _count_880(open_), _count_880(high)
        prev.update({"date": str(d), "up": up, "down": down,
                     "amount": float(amount) if _finite(amount) else None})
        if total is not None and up is not None and down is not None and total >= up + down:
            prev["flat"] = total - up - down
    if r6 is not None:
        prev["limit_up"], prev["limit_down"] = _count_880(r6[3]), _count_880(r6[1])
        if prev["date"] is None:
            prev["date"] = str(r6[0])
    return prev


def build_breadth_880(ctx: Any) -> Dict[str, Any]:
    """同源 880005/880006 涨跌家数（旧 8800 `api_breadth_880`，`engine/server.py:979-987`）。

    today ← 行情源快照（涨/跌/涨停/跌停/总数/成交额，平＝总数−涨−跌）；
    prev  ← 880005/880006 昨日日线（旧端读 vipdoc `.day`，新版走 `ctx.quotes.daily_bars`，
            同一份数据源、不同通道）。两源都不可达 → 对应字段 null（不编造）。

    盘后（`postclose`）先查落盘缓存，命中直接返回（重启后首屏不再拉两块快照 + 两条日线）；
    算完只在「涨跌家数有效 + 数据日 == 应有交易日」时落盘（铁律：空/降级不写）。
    """
    postclose = _is_postclose(ctx)
    expected8 = _expected_date8(ctx) if postclose else ""
    if postclose:
        hit = _breadth_disk_get(ctx, expected8)
        if hit is not None:
            return hit
    # 数据日 = 快照所代表的交易日（880005 日线末根），**不是自然日**。
    # 周末/节假日读到的就是最近交易日收盘；标成自然日就是「昨天冒充今天」（主人 2026-11-07 提醒）。
    snap8 = ""
    try:
        rows5_all = _day_880(ctx, "880005")
        if rows5_all:
            snap8 = str(rows5_all[-1][0])
    except Exception:  # noqa: BLE001 - 取不到日线 → 退回自然日（与旧行为一致）
        snap8 = ""
    today8 = snap8 or _dt.datetime.now().strftime("%Y%m%d")
    today: Dict[str, Any] = {"date": today8, "up": None, "down": None, "flat": None,
                             "limit_up": None, "limit_down": None, "total": None,
                             "amount": None}
    s5 = _snapshot_880(ctx, "880005")
    if s5 is not None:
        up, down, total, amount = s5
        today["up"], today["down"], today["amount"] = up, down, amount
        if total is not None and total >= up + down:
            today["total"] = total
            today["flat"] = total - up - down
    s6 = _snapshot_880(ctx, "880006")
    if s6 is not None:
        today["limit_up"], today["limit_down"] = s6[0], s6[1]
    body = {"today": today, "prev": _prev_880(ctx, today8)}
    if postclose:
        # 数据日 = today.date（已经是快照代表的交易日），与应有交易日一致才落盘
        data8 = str(today.get("date") or expected8)
        if data8 == expected8:
            _breadth_disk_put(ctx, data8, body)
    return body


# ---------------------------------------------------------------- /temperature_latest.json

# 旧端 `temperature_latest.json` 的**全量顶层键**（实读样本 2026-10-23，42 行）。
# 降级骨架逐键同构（`dimensions` 四维各带自己的子键），值一律 None —— 不编造数字。
TEMPERATURE_SKELETON = {
    "date": None,
    "computed_at": None,
    "regime": None,
    "valuation_source": None,
    "dims_valid": None,
    "temperature_raw_sum": None,
    "dimensions": {
        "valuation": {"pe": None, "percentile": None, "score": None},
        "volume": {"amount_now_yi": None, "amount_20d_yi": None, "ratio": None, "score": None},
        "trend": {"close": None, "ma20": None, "ma20_prev": None, "dist_pct": None, "score": None},
        "sentiment": {"up": None, "down": None, "ratio": None, "score": None},
    },
    "temperature": None,
    "band": None,
    "cap_raw": None,
    "cap_effective": None,
    "cap_label": None,
    "note": None,
    "regime_note": None,
    "single_stock_cap": None,
}


def build_temperature(ctx: Any) -> Any:
    """市场温度（源已退役废弃，批 2a 摘除读取分支）：固定返回同构空骨架。"""
    return copy.deepcopy(TEMPERATURE_SKELETON)


# ---------------------------------------------------------------- 根路径路由


def register_root(ctx: Any) -> APIRouter:
    """根路径兼容入口（manifest backend.root_entry='register_root' ⇒ 挂到 /api）。"""
    router = APIRouter()

    @router.get("/breadth_880.json")
    def breadth_880() -> Dict[str, Any]:
        return build_breadth_880(ctx)

    @router.get("/temperature_latest.json")
    def temperature_latest() -> Any:
        return build_temperature(ctx)

    return router
