# -*- coding: utf-8 -*-
"""thermometer 插件后端：情绪温度计的「口径元信息」（只读）。

## 分工（2026-10-29）

| 事 | 谁做 | 页面怎么拿 |
|---|---|---|
| 情绪指数 / 六因子 / 盘面原始值 / stage | `emotion` 插件（口径唯一源，v2.0） | 前端 `ctx.api.get('/api/p/emotion/payload')` |
| 恐慌广度 / 四项 / 成交额 / 量能 | core `panic_calc` → 旧仓 `engine/collectors/panic_breadth.py` | 前端 `ctx.api.get('/api/panic')` |
| 恐慌口径断点 + 序列库行数 | **本模块** `/meta` | 页面图例与章节注脚 |

**本插件不算任何指标**：不重算情绪分、不重算恐慌广度、不碰 `track_pool.db`、不写
`data/panel/`。它只做三件事：拼版面、把两个已有读数放在同一屏、把两个口径的分母
（60 日 / 250 日）与一个历史断点标清楚。

**为什么读 `panic_breadth.json` 也要走白名单**：断点日期（哪一天起加了量能项）只能从
序列库里「哪些行带 amount 字段」看出来；`/api/panic` 只回今日的 volume，历史行不带。
读它用 `ctx.panel_json("panic_breadth")`（manifest `data.panel` 已声明），**只读、不写**，
也不重算任何分位——纯粹数行。

**为什么断点日期是常量而不是「自动取第一行带 amount 的日期」**：今日的恐慌值是快照现算
（`mode=close`），还没落库，所以「第一行带 amount 的日期」今天是空集。常量 `CALIBER_BREAK`
= 主人 2026-10-29 定下的口径切换日；`/meta` 同时回 `store.four_item_first` 与 `drift`：
等哪天序列库真的落了四项行，若与常量不一致会在这里显式报出来，不静默改口。

拆卸：删 `app/plugins/thermometer/` 整个目录 + 删 `app/web/shell.js` NAV 里
`thermometer::thermometer.main` 一行。core 零改动。
"""
from __future__ import annotations

import copy
import importlib.util as _ilu
import sys
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query

from app.core import paths
from app.core.contract import get_hook, get_sim_context, is_replay

# 兄弟模块加载（与 emotion / concept 同款三级兜底）：生产时 core 用 spec_from_file_location
# 加载 backend，本模块没有父包；pytest 里走 app.plugins.thermometer 包导入。
try:                                        # 1) 包导入
    from . import dims as _dims  # type: ignore
except ImportError:                             # pragma: no cover - core 按文件加载时走这里
    try:                                    # 2) 项目根在 sys.path 时的绝对导入
        from app.plugins.thermometer import dims as _dims  # type: ignore
    except ImportError:                     # 3) 按路径加载同目录兄弟模块
        _here = Path(__file__).resolve().parent
        _spec = _ilu.spec_from_file_location("_panel_v2_thermometer_dims", _here / "dims.py")
        if _spec is None or _spec.loader is None:
            raise ImportError("无法加载 thermometer 的 dims 模块")
        _dims = _ilu.module_from_spec(_spec)  # type: ignore
        sys.modules[_spec.name] = _dims
        _spec.loader.exec_module(_dims)

try:
    from . import breadth as _breadth  # type: ignore
except ImportError:                             # pragma: no cover - core 按文件加载时走这里
    try:
        from app.plugins.thermometer import breadth as _breadth  # type: ignore
    except ImportError:
        _here = Path(__file__).resolve().parent
        _spec = _ilu.spec_from_file_location("_panel_v2_thermometer_breadth", _here / "breadth.py")
        if _spec is None or _spec.loader is None:
            raise ImportError("无法加载 thermometer 的 breadth 模块")
        _breadth = _ilu.module_from_spec(_spec)  # type: ignore
        sys.modules[_spec.name] = _breadth
        _spec.loader.exec_module(_breadth)

#: 恐慌广度四项口径（含量能）首日。此处是唯一一处写死，`/meta` 与页面图例都取自它。
CALIBER_BREAK = "20261029"
#: 主力资金：**降级路径**——一次请求拿全A指数 880008 的 5 日「净额 / 占成交」（eltdx money_flow.daily）。
#: 正常路径改读 L2 历史序列（panel 白名单 `FLOW_SERIES_NAME`）：序列在就不用发这个请求。
INDEX_FLOW_CODE = "sh880008"
#: 本进程内缓存秒数（页面刷新不重复打服务器；日频指标 60s 足够）
INDEX_FLOW_TTL = 60.0
#: 单次取数超时秒（请求路径上的硬上限，超时就把该项标缺，不让页面挂着）
INDEX_FLOW_TIMEOUT = 5.0
_INDEX_FLOW_CACHE: Dict[str, Any] = {"at": 0.0, "doc": None, "ctx_id": 0}
#: 位置维度 880008 只读内存补尾配置（仅实盘态且本地文件缺/滞后时触发，零落盘）
INDEX_880008_CODE = "sh880008"
INDEX_880008_TTL = 60.0
INDEX_880008_TIMEOUT = 5.0
_INDEX_880008_CACHE: Dict[str, Any] = {"at": 0.0, "rows": None, "ctx_id": 0, "count": 0}
_DEFAULT_CTX: Any = None

#: 回放态专用只读内存缓存（按 watermark_d8 隔离，绝不污染实盘缓存）
_REPLAY_CACHE_LOCK = threading.RLock()
_REPLAY_CACHE_MAX = 8
_REPLAY_META_CACHE: "OrderedDict[tuple[Any, ...], Dict[str, Any]]" = OrderedDict()
_REPLAY_DIMS_SRC_CACHE: "OrderedDict[tuple[Any, ...], Dict[str, Any]]" = OrderedDict()


def clear_replay_cache() -> None:
    """清空温度计回放态只读内存缓存（供停止回放或单测调用）。"""
    with _REPLAY_CACHE_LOCK:
        _REPLAY_META_CACHE.clear()
        _REPLAY_DIMS_SRC_CACHE.clear()


def _now_dt() -> datetime:
    """当前本地时间（独立函数，便于单测 monkeypatch）。"""
    return datetime.now()


def _norm_d8(val: Any) -> str:
    """日期规整为 8 位 YYYYMMDD；非法返回空串。"""
    s = str(val or "").replace("-", "").strip()[:8]
    return s if len(s) == 8 and s.isdigit() else ""


def _sim_watermark(ctx: Any = None) -> tuple[bool, str]:
    """回放态返回 `(True, W_daily)`；实盘态返回 `(False, "")`。"""
    sim = getattr(ctx, "sim", None) if ctx is not None else None
    if sim is not None and callable(getattr(sim, "is_replay", None)):
        if not sim.is_replay():
            return False, ""
        wm_fn = getattr(sim, "daily_watermark", None)
        wm = str(wm_fn() or "") if callable(wm_fn) else ""
        wm = wm.replace("-", "")[:8]
        return True, (wm if len(wm) == 8 and wm.isdigit() else "")
    if not is_replay():
        return False, ""
    sc = get_sim_context()
    wm = str(getattr(sc, "daily_watermark", "") or "").replace("-", "")[:8]
    return True, (wm if len(wm) == 8 and wm.isdigit() else "")


def _index_flow(ctx: Any = None) -> Dict[str, Any]:
    """【降级路径】取全A指数 880008 最近 5 日主力资金（经 `ctx.quotes.money_flow_daily`，**一次请求**）。

    只在 L2 历史序列（panel 白名单 `FLOW_SERIES_NAME`）读不到时调用；正常路径不发这个请求。
    回放态彻底禁用实时外部兜底且绝不读写 `_INDEX_FLOW_CACHE`。
    返回 `{"rows": [{date, main_ratio, main_net, amount}, ...], "reason": ""}`，行已按日期升序。
    eltdx 不可用 / 超时 / 空 → rows=[] + reason（页面把该项标「缺分位」，不编）。
    """
    active = ctx if ctx is not None else _DEFAULT_CTX
    in_replay, _ = _sim_watermark(active)
    if in_replay:
        return {"rows": [], "reason": "回放态已禁用实时主力资金外部兜底"}
    ctx_id = id(active) if active is not None else 0
    now = time.time()
    cached = _INDEX_FLOW_CACHE.get("doc")
    if (
        cached is not None
        and _INDEX_FLOW_CACHE.get("ctx_id") == ctx_id
        and now - float(_INDEX_FLOW_CACHE.get("at") or 0) < INDEX_FLOW_TTL
    ):
        return cached

    qs = getattr(active, "quotes", None) if active is not None else None
    fn = getattr(qs, "money_flow_daily", None) if qs is not None else None
    if not callable(fn):
        doc = {"rows": [], "reason": "ctx.quotes.money_flow_daily 不可用"}
        _INDEX_FLOW_CACHE.update(at=now, doc=doc, ctx_id=ctx_id)
        return doc

    def _fetch() -> list:
        return list(fn(INDEX_FLOW_CODE) or [])

    try:
        with ThreadPoolExecutor(max_workers=1) as ex:
            rows = ex.submit(_fetch).result(timeout=INDEX_FLOW_TIMEOUT)
        doc = {"rows": rows, "reason": "" if rows else "接口返回空"}
    except Exception as exc:  # noqa: BLE001 - 取不到就标缺，不让页面挂
        doc = {"rows": [], "reason": "eltdx money_flow.daily(%s) 失败：%s" % (INDEX_FLOW_CODE, type(exc).__name__)}
    _INDEX_FLOW_CACHE.update(at=now, doc=doc, ctx_id=ctx_id)
    return doc


def _fetch_880008_bars(ctx: Any, count: int) -> List[Dict[str, Any]]:
    """只读经 `ctx.quotes.daily_bars` 拉取 880008 日线（60s 内存缓存 + 5s 超时 + 15:05 前丢弃未收盘日）。"""
    active = ctx if ctx is not None else _DEFAULT_CTX
    in_replay, _ = _sim_watermark(active)
    if in_replay:
        return []
    ctx_id = id(active) if active is not None else 0
    now = time.time()
    cached = _INDEX_880008_CACHE.get("rows")
    if (
        isinstance(cached, list)
        and _INDEX_880008_CACHE.get("ctx_id") == ctx_id
        and int(_INDEX_880008_CACHE.get("count") or 0) >= count
        and now - float(_INDEX_880008_CACHE.get("at") or 0.0) < INDEX_880008_TTL
    ):
        return list(cached)

    qs = getattr(active, "quotes", None) if active is not None else None
    fn = getattr(qs, "daily_bars", None) if qs is not None else None
    if not callable(fn):
        return []

    def _fetch() -> list:
        return list(fn(INDEX_880008_CODE, count=count) or [])

    try:
        with ThreadPoolExecutor(max_workers=1) as ex:
            bars = ex.submit(_fetch).result(timeout=INDEX_880008_TIMEOUT)
    except Exception:  # noqa: BLE001 - 取不到保持静默降级
        return []

    rows: List[Dict[str, Any]] = []
    for b in bars:
        t = getattr(b, "time", None)
        d8 = _norm_d8(t.strftime("%Y%m%d") if hasattr(t, "strftime") else getattr(b, "date", ""))
        close_v = _dims._f(getattr(b, "close", None))
        if not d8 or close_v is None or close_v <= 0:
            continue
        open_v = _dims._f(getattr(b, "open", None))
        high_v = _dims._f(getattr(b, "high", None))
        low_v = _dims._f(getattr(b, "low", None))
        amt_v = _dims._f(getattr(b, "amount", None))
        rows.append({
            "date": d8,
            "open": open_v if open_v is not None else close_v,
            "high": high_v if high_v is not None else close_v,
            "low": low_v if low_v is not None else close_v,
            "close": close_v,
            "amount": amt_v or 0.0,
            "source": "quotes_live_tail",
        })
    rows.sort(key=lambda r: r["date"])
    now_dt = _now_dt()
    if rows and rows[-1]["date"] == now_dt.strftime("%Y%m%d") and (now_dt.hour, now_dt.minute) < (15, 5):
        rows = rows[:-1]
    _INDEX_880008_CACHE.update(at=now, rows=list(rows), ctx_id=ctx_id, count=count)
    return rows


def _patch_index_880008(ctx: Any, index: Dict[str, Any], target_asof: str) -> Dict[str, Any]:
    """实盘态若 880008 本地序列缺失/不足 300 根或滞后于情绪侧 asof，经 ctx.quotes 只读内存补尾。"""
    in_replay, _ = _sim_watermark(ctx)
    if in_replay:
        return index
    base_rows = list((index or {}).get("rows") or [])
    last_d8 = _norm_d8(base_rows[-1].get("date")) if base_rows else ""
    target8 = _norm_d8(target_asof)
    need_full = len(base_rows) < _dims.POSITION_MIN_ROWS
    need_tail = bool(target8 and (not last_d8 or last_d8 < target8))
    if not need_full and not need_tail:
        return index

    fetched = _fetch_880008_bars(ctx, 400 if need_full else 30)
    if not fetched:
        return index

    by_date: Dict[str, Dict[str, Any]] = {}
    for r in base_rows:
        d8 = _norm_d8(r.get("date"))
        if d8:
            by_date[d8] = r
    for r in fetched:
        by_date[r["date"]] = r
    merged = [by_date[d] for d in sorted(by_date)]
    meta = dict((index or {}).get("meta") or {})
    meta["tail_patched"] = True
    meta["merged_last"] = merged[-1]["date"]
    prev_eltdx = _norm_d8(meta.get("eltdx_last"))
    meta["eltdx_last"] = max(prev_eltdx, fetched[-1]["date"]) if prev_eltdx else fetched[-1]["date"]
    return {"rows": merged, "meta": meta, "reason": ""}
#: 断点的展示文案（图例与竖线标注共用）
CALIBER_BREAK_LABEL = "此前三项口径 / 此后四项含量能"
#: 位置序列文件名（880008 全A指数日线，由 tools/market_temp/index_880008_daily.py 写入）
INDEX_FILE = "index_880008_series.json"
#: 全市场两融序列文件名（由 tools/market_temp/margin_market_daily.py 写入）
MARGIN_FILE = "margin_market_series.json"
#: 东财免费龙虎榜日汇总序列文件名（由 tools/market_temp/dragon_market_daily.py 写入）
DRAGON_FILE = "dragon_market_series.json"
#: 温度计轻快照白名单刷新脚本名（供 POST /api/shell/run-script 触发，本插件保持纯只读）
REFRESH_SCRIPT_KEY = "thermometer_refresh"
#: 轻快照三件套定义（key, 文件名, 展示名）
SNAPSHOT_FILES = (
    ("index_880008", INDEX_FILE, "880008 日线"),
    ("margin_market", MARGIN_FILE, "两融净买"),
    ("dragon_market", DRAGON_FILE, "龙虎榜汇总"),
)
#: 主力资金历史序列的 panel 白名单名（core `paths.READABLE_PANEL` 登记 + manifest `data.panel` 声明）；
#: 文件名本体只在 `dims.FLOW_SERIES_FILE` 定义一次，报错文案引用它。
FLOW_SERIES_NAME = "index_flow_series_880008"
#: 龙虎榜缓存目录名（夏天-activity/工具/xiaoshi_cache，hithink 只读产物）
DRAGON_CACHE_DIRNAME = "xiaoshi_cache"
#: 三项口径的历史行数（截至 2026-10-29 实测 1264 行；只用于页面注脚的填空，不参与判断）
THREE_ITEM_NOTE = "三项口径：跌停占比 / 上涨占比 / 全A中位"
FOUR_ITEM_NOTE = "四项口径：前三项 + 量能（当日全天额 ÷ 昨日全天额）"

#: 判定「这一行是四项口径」的字段：旧仓 `turnover_context` 落的是 amount/amount_ratio
FOUR_ITEM_FIELDS = ("amount", "amount_ratio")


def _row_has_amount(row: Dict[str, Any]) -> bool:
    """该行是否带量能原始值（= 四项口径行的充分标记）。"""
    return any(row.get(key) is not None for key in FOUR_ITEM_FIELDS)


def _dates(rows: List[Dict[str, Any]]) -> List[str]:
    out = []
    for row in rows:
        date = row.get("date")
        if date:
            out.append(str(date))
    return out


def caliber(doc: Dict[str, Any]) -> Dict[str, Any]:
    """序列库 → 口径元信息（纯函数，输入是 `panic_breadth.json` 解析后的 dict）。"""
    rows = [r for r in (doc.get("series") or []) if isinstance(r, dict)]
    four = [r for r in rows if _row_has_amount(r)]
    three_n = len(rows) - len(four)
    dates = _dates(rows)
    first_four = None
    if four:
        first_four = str(four[0].get("date") or "") or None

    # 序列库若已落四项行，首日必须与常量一致；不一致就上报，不静默改口
    drift = None
    if first_four and first_four != CALIBER_BREAK:
        drift = {
            "store_four_item_first": first_four,
            "declared_break": CALIBER_BREAK,
            "why": "序列库首条四项行与常量不同：要么序列库被回填、要么口径又变了，需人工确认后改常量",
        }

    return {
        "ok": True,
        "break_from": CALIBER_BREAK,
        "break_label": CALIBER_BREAK_LABEL,
        "three_item_note": THREE_ITEM_NOTE,
        "four_item_note": FOUR_ITEM_NOTE,
        "store": {
            "rows": len(rows),
            "first": dates[0] if dates else None,
            "last": dates[-1] if dates else None,
            "three_item_rows": three_n,
            "four_item_rows": len(four),
            "four_item_first": first_four,
        },
        "drift": drift,
        "windows": {"emotion_days": 60, "panic_days": 250},
        "note": ("恐慌广度序列库只读；今日读数由 /api/panic 快照现算（四项口径首日），"
                 "断点左右不可直接连线比较"),
    }


def _degraded(reason: str) -> Dict[str, Any]:
    """序列库读不到：断点常量照给（页面还要标断点），行数一律 None —— 不编 0。"""
    return {
        "ok": False,
        "reason": reason,
        "break_from": CALIBER_BREAK,
        "break_label": CALIBER_BREAK_LABEL,
        "three_item_note": THREE_ITEM_NOTE,
        "four_item_note": FOUR_ITEM_NOTE,
        "store": {
            "rows": None,
            "first": None,
            "last": None,
            "three_item_rows": None,
            "four_item_rows": None,
            "four_item_first": None,
        },
        "drift": None,
        "windows": {"emotion_days": 60, "panic_days": 250},
        "note": "序列库不可读：断点常量照用，行数显示「缺」",
    }


def _snapshot_status(data_dir: Any) -> Dict[str, Any]:
    """纯只读 os.stat 检查温度计三份轻快照是否存在及最新 mtime。"""
    base = Path(data_dir) if data_dir is not None else None
    files: Dict[str, Any] = {}
    missing: list = []
    for key, filename, label in SNAPSHOT_FILES:
        exists = False
        mtime = None
        if base is not None:
            p = base / filename
            try:
                if p.is_file() and p.stat().st_size > 0:
                    exists = True
                    mtime = int(p.stat().st_mtime)
            except OSError:
                exists = False
        files[key] = {"exists": exists, "mtime": mtime, "file": filename, "label": label}
        if not exists:
            missing.append({"key": key, "file": filename, "label": label})
    return {
        "files": files,
        "missing": missing,
        "missing_count": len(missing),
    }


def register(ctx) -> APIRouter:
    global _DEFAULT_CTX
    _DEFAULT_CTX = ctx
    router = APIRouter()

    @router.get("/meta")
    def meta() -> Dict[str, Any]:
        """口径元信息：断点日期、序列库行数、三项/四项计数与轻快照状态。只读白名单文件。"""
        in_replay, wm8 = _sim_watermark(ctx)
        meta_key = (id(ctx), str(getattr(ctx, "data_dir", "") or ""), wm8) if (in_replay and wm8) else None
        if meta_key is not None:
            with _REPLAY_CACHE_LOCK:
                cached_meta = _REPLAY_META_CACHE.get(meta_key)
                if cached_meta is not None:
                    _REPLAY_META_CACHE.move_to_end(meta_key)
                    return copy.deepcopy(cached_meta)
        snaps = _snapshot_status(getattr(ctx, "data_dir", None))
        try:
            doc = ctx.panel_json("panic_breadth")
        except (PermissionError, FileNotFoundError) as exc:
            out = _degraded("%s: %s" % (type(exc).__name__, exc))
            out["refresh_script"] = REFRESH_SCRIPT_KEY
            out["snapshots"] = snaps
            return out
        if not isinstance(doc, dict):
            out = _degraded("panic_breadth.json 结构不符（顶层不是对象）")
            out["refresh_script"] = REFRESH_SCRIPT_KEY
            out["snapshots"] = snaps
            return out
        if in_replay:
            raw_series = doc.get("series") or []
            sliced = [
                r for r in raw_series
                if isinstance(r, dict)
                and wm8
                and str(r.get("date") or "").replace("-", "")[:8] <= wm8
            ]
            doc = dict(doc, series=sliced)
        out = caliber(doc)
        out["refresh_script"] = REFRESH_SCRIPT_KEY
        out["snapshots"] = snaps
        if meta_key is not None:
            with _REPLAY_CACHE_LOCK:
                _REPLAY_META_CACHE[meta_key] = copy.deepcopy(out)
                _REPLAY_META_CACHE.move_to_end(meta_key)
                while len(_REPLAY_META_CACHE) > _REPLAY_CACHE_MAX:
                    _REPLAY_META_CACHE.popitem(last=False)
        return out

    @router.get("/dims")
    def dims(promo_rate: Optional[float] = Query(None, ge=0.0, le=1.0, description="emotion 今日涨停连板率（比例，0.20 = 20% 基准）"),
             promo_base: Optional[int] = Query(None, ge=0, description="emotion 今日涨停连板率分母（昨日全涨停家数，兼容老昨日2板分母）"),
             promo_label: Optional[str] = Query(None, description="emotion 今日晋级率主口径名称（默认 涨停连板率）"),
             panic_median_q: Optional[float] = Query(None, ge=0.0, le=100.0, description="/api/panic 全A中位项的 250 日分位（百分数）"),
             panic_amount_q: Optional[float] = Query(None, ge=0.0, le=100.0, description="/api/panic 量能项的 250 日分位（百分数）"),
             panic_median: Optional[float] = Query(None, description="/api/panic 全A中位原始值（%）"),
             panic_amount: Optional[float] = Query(None, description="/api/panic 量能原始值（成交额/昨日，×）")) -> Dict[str, Any]:
        """四维拆解（广度/接力/资金/位置）：子项分位 + 方向统一 + 维内等权。

        上游事实由前端透传（它们各有 owner）：晋级率两项来自 emotion payload，
        全A中位与量能的原始值/250 日分位来自 `/api/panic`。不传 → 该项标「缺」不参与，**不填 0**。
        只读：`track_pool.db`（sentiment 收盘行，`PRAGMA query_only=ON`）；
        位置序列（`ctx.data_dir` 下的盘后产物）与主力资金序列（`data/panel/`，走 panel 白名单
        `index_flow_series_880008`）都是只读文件，插件不连行情源。
        """
        in_replay, wm8 = _sim_watermark(ctx)
        rows: list = []
        row_source = "sentiment"
        emo_hook = get_hook("emotion.daily_history")
        if callable(emo_hook):
            try:
                got = emo_hook(min_days=260)
                if isinstance(got, tuple) and len(got) == 2 and got[0]:
                    rows, row_source = list(got[0]), str(got[1] or "emotion_v2")
            except Exception:  # noqa: BLE001 - 钩子异常回退 sentiment
                rows, row_source = [], "sentiment"

        if not rows:
            conn = ctx.db_read("track_pool.db")
            try:
                rows = _dims.load_sentiment(conn)
                row_source = "sentiment"
            finally:
                conn.close()
        if not rows:
            return {"ok": False, "reason": "track_pool.db 里既无 emotion v2.0 日线也无 sentiment ts='close' 行",
                    "dims": [], "missing": []}

        # 只读序列：龙虎榜（hithink 缓存 + 东财免费日汇总回退）+ 位置（880008）+ 两融（全市场汇总）+ 恐慌广度量能序列 + 主力资金（L2）
        src_key = (
            (id(ctx), str(getattr(ctx, "data_dir", "") or ""), str(paths.SUMMER_TOOLS_DIR), wm8)
            if (in_replay and wm8)
            else None
        )
        cached_src: Optional[Dict[str, Any]] = None
        if src_key is not None:
            with _REPLAY_CACHE_LOCK:
                cached_src = _REPLAY_DIMS_SRC_CACHE.get(src_key)
                if cached_src is not None:
                    _REPLAY_DIMS_SRC_CACHE.move_to_end(src_key)

        if cached_src is not None:
            dragon = cached_src["dragon"]
            dragon_series = cached_src["dragon_series"]
            index = cached_src["index"]
            margin_series = cached_src["margin_series"]
            panic_series = cached_src["panic_series"]
            flow_series = cached_src["flow_series"]
        else:
            if in_replay:
                dragon = _dims.load_dragon_series(Path(paths.SUMMER_TOOLS_DIR) / DRAGON_CACHE_DIRNAME, max_date8=wm8)
                dragon_series = _dims.load_dragon_series_file(Path(ctx.data_dir) / DRAGON_FILE, max_date8=wm8)
                index = _dims.load_index_series(Path(ctx.data_dir) / INDEX_FILE, max_date8=wm8)
                margin_series = _dims.load_margin_series(Path(ctx.data_dir) / MARGIN_FILE, max_date8=wm8)
            else:
                dragon = _dims.load_dragon_series(Path(paths.SUMMER_TOOLS_DIR) / DRAGON_CACHE_DIRNAME)
                dragon_series = _dims.load_dragon_series_file(Path(ctx.data_dir) / DRAGON_FILE)
                index = _dims.load_index_series(Path(ctx.data_dir) / INDEX_FILE)
                index = _patch_index_880008(ctx, index, _norm_d8(rows[-1].get("trade_date")))
                margin_series = _dims.load_margin_series(Path(ctx.data_dir) / MARGIN_FILE)
            try:
                raw_panic = ctx.panel_json("panic_breadth")
                panic_series = (
                    _dims.parse_panic_series(raw_panic, max_date8=wm8)
                    if in_replay
                    else _dims.parse_panic_series(raw_panic)
                )
            except (FileNotFoundError, PermissionError, ValueError) as exc:
                panic_series = {"rows": [], "reason": "%s: %s" % (type(exc).__name__, exc)}
            # 主力资金：优先读 panel 白名单里的 L2 历史序列（507 条 → 250 日分位）；读不到才退回一次实时请求（回放态禁用）
            try:
                raw_flow = ctx.panel_json(FLOW_SERIES_NAME)
                flow_series = (
                    _dims.parse_index_flow_series(raw_flow, max_date8=wm8)
                    if in_replay
                    else _dims.parse_index_flow_series(raw_flow)
                )
            except (FileNotFoundError, PermissionError, ValueError) as exc:
                # 白名单未登记 / 文件缺失 / 顶层不是对象 → 降级，不抛到页面
                flow_series = {"rows": [], "meta": {}, "latest": {},
                               "reason": "主力资金序列不可读（%s: %s）" % (type(exc).__name__, exc)}
            if src_key is not None:
                with _REPLAY_CACHE_LOCK:
                    _REPLAY_DIMS_SRC_CACHE[src_key] = {
                        "dragon": dragon,
                        "dragon_series": dragon_series,
                        "index": index,
                        "margin_series": margin_series,
                        "panic_series": panic_series,
                        "flow_series": flow_series,
                    }
                    _REPLAY_DIMS_SRC_CACHE.move_to_end(src_key)
                    while len(_REPLAY_DIMS_SRC_CACHE) > _REPLAY_CACHE_MAX:
                        _REPLAY_DIMS_SRC_CACHE.popitem(last=False)

        index_flow = None if (flow_series["rows"] or in_replay) else _index_flow(ctx)
        return _dims.build_dims(
            rows, index,
            promo_rate=promo_rate,
            promo_base=promo_base,
            promo_label=promo_label,
            panic_median_q=panic_median_q,
            panic_amount_q=panic_amount_q,
            panic_median=panic_median,
            panic_amount=panic_amount,
            flow_series=flow_series,
            index_flow=index_flow,
            dragon=dragon,
            row_source=row_source,
            panic_series=panic_series,
            margin_series=margin_series,
            dragon_series=dragon_series,
        )

    def _build_replay_meta_for_wm(wm8: str) -> Optional[Dict[str, Any]]:
        w8 = _norm_d8(wm8)
        if not w8:
            return None
        meta_key = (id(ctx), str(getattr(ctx, "data_dir", "") or ""), w8)
        with _REPLAY_CACHE_LOCK:
            cached = _REPLAY_META_CACHE.get(meta_key)
            if cached is not None:
                _REPLAY_META_CACHE.move_to_end(meta_key)
                return copy.deepcopy(cached)
        snaps = _snapshot_status(getattr(ctx, "data_dir", None))
        try:
            doc = ctx.panel_json("panic_breadth")
        except (PermissionError, FileNotFoundError):
            return None
        if not isinstance(doc, dict):
            return None
        raw_series = doc.get("series") or []
        sliced = [
            r for r in raw_series
            if isinstance(r, dict)
            and str(r.get("date") or "").replace("-", "")[:8] <= w8
        ]
        out = caliber(dict(doc, series=sliced))
        out["refresh_script"] = REFRESH_SCRIPT_KEY
        out["snapshots"] = snaps
        with _REPLAY_CACHE_LOCK:
            _REPLAY_META_CACHE[meta_key] = copy.deepcopy(out)
            _REPLAY_META_CACHE.move_to_end(meta_key)
            while len(_REPLAY_META_CACHE) > _REPLAY_CACHE_MAX:
                _REPLAY_META_CACHE.popitem(last=False)
        return out

    def _build_replay_dims_src_for_wm(wm8: str) -> Dict[str, Any]:
        w8 = _norm_d8(wm8)
        src_key = (id(ctx), str(getattr(ctx, "data_dir", "") or ""), str(paths.SUMMER_TOOLS_DIR), w8)
        with _REPLAY_CACHE_LOCK:
            cached = _REPLAY_DIMS_SRC_CACHE.get(src_key)
            if cached is not None:
                _REPLAY_DIMS_SRC_CACHE.move_to_end(src_key)
                return cached
        dragon = _dims.load_dragon_series(Path(paths.SUMMER_TOOLS_DIR) / DRAGON_CACHE_DIRNAME, max_date8=w8)
        dragon_series = _dims.load_dragon_series_file(Path(ctx.data_dir) / DRAGON_FILE, max_date8=w8)
        index = _dims.load_index_series(Path(ctx.data_dir) / INDEX_FILE, max_date8=w8)
        margin_series = _dims.load_margin_series(Path(ctx.data_dir) / MARGIN_FILE, max_date8=w8)
        try:
            raw_panic = ctx.panel_json("panic_breadth")
            panic_series = _dims.parse_panic_series(raw_panic, max_date8=w8)
        except (FileNotFoundError, PermissionError, ValueError) as exc:
            panic_series = {"rows": [], "reason": "%s: %s" % (type(exc).__name__, exc)}
        try:
            raw_flow = ctx.panel_json(FLOW_SERIES_NAME)
            flow_series = _dims.parse_index_flow_series(raw_flow, max_date8=w8)
        except (FileNotFoundError, PermissionError, ValueError) as exc:
            flow_series = {"rows": [], "meta": {}, "latest": {},
                           "reason": "主力资金序列不可读（%s: %s）" % (type(exc).__name__, exc)}
        bundle = {
            "dragon": dragon,
            "dragon_series": dragon_series,
            "index": index,
            "margin_series": margin_series,
            "panic_series": panic_series,
            "flow_series": flow_series,
        }
        if w8:
            with _REPLAY_CACHE_LOCK:
                _REPLAY_DIMS_SRC_CACHE[src_key] = bundle
                _REPLAY_DIMS_SRC_CACHE.move_to_end(src_key)
                while len(_REPLAY_DIMS_SRC_CACHE) > _REPLAY_CACHE_MAX:
                    _REPLAY_DIMS_SRC_CACHE.popitem(last=False)
        return bundle

    def _prewarm_replay(wm8: str) -> Dict[str, Any]:
        w8 = _norm_d8(wm8)
        if not w8:
            return {"ok": False, "reason": "invalid_wm8"}
        meta_doc = _build_replay_meta_for_wm(w8)
        src_doc = _build_replay_dims_src_for_wm(w8)
        return {
            "ok": True,
            "wm8": w8,
            "meta_ready": meta_doc is not None,
            "dims_src_ready": bool(src_doc),
        }

    reg_hook = getattr(ctx, "register_hook", None)
    if callable(reg_hook):
        reg_hook("thermometer.prewarm_replay", _prewarm_replay)
        reg_hook("thermometer.clear_replay_cache", clear_replay_cache)

    @router.get("/breadth_880")
    def breadth_880() -> Dict[str, Any]:
        """同源 880005/880006 涨跌家数。"""
        return _breadth.build_breadth_880(ctx)

    return router
