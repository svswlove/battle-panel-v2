# -*- coding: utf-8 -*-
"""dashboard 插件根路径兼容路由（看板/三道门/状态/搜索/通配 {name}.json，批 4 迁入）。"""
from __future__ import annotations

import contextlib
import os
import re
import time
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, HTTPException, Query
from fastapi.routing import APIRoute
from starlette.routing import Match

from app.core import paths as core_paths
from app.shared.codes import suffix_of as _suffix_of
from app.shared.holdings import (
    label_stale as _label_stale,
    paper_holdings_view as _paper_holdings_view,
    prev_close as _prev_close,
    quote_of as _quote_of,
    quotes_for as _quotes_for,
    resolve_holdings as _resolve_holdings,
    stop_distance_state as _stop_distance_state,
    trade_mode as _trade_mode,
    worst_severity as _worst,
)
from app.shared.panel_io import (
    name_index as _name_index,
    name_of as _name_of,
    read_panel as _panel,
    read_panel_or_404 as _panel_or_404,
    read_state as _state,
)
from app.shared.values import fmt_num as _num, is_finite as _finite, now_str as _now, parse_ts as _parse_ts

_SHELL_VERSION = datetime.now().strftime("%Y%m%d%H%M%S")
GATES_VERSION = "v1-20260914"
ALERTS_VERSION = "v1-20260912"

GATE_EMOTION_LIMIT_UP_RED = 30        # 情绪门 RED：涨停 < 30（退潮加速）
GATE_EMOTION_LIMIT_DOWN_RED = 25      # 情绪门 RED：跌停 > 25
GATE_EMOTION_LIMIT_UP_GREEN = 70      # 情绪门 GREEN：涨停 ≥ 70
GATE_EMOTION_LIMIT_DOWN_GREEN = 15    # 情绪门 GREEN：跌停 ≤ 15
GATE_APPROACH_PCT = 1.0               # 持仓门黄档：距止损线 ≤1%
GATE_DATA_STALE_SECONDS = 900         # data_asof 过期阈值（15 分钟）

# engine/state 只读状态文件名（0.3.0）：旧 8800 `/api/status` 的 `trade_mode` 与
# `kill_switch_active`/`kill_reason` 直接来自这两个文件。core 的 `ctx.state_json(name)`
# （N2 落地）读的就是 `paths.WRITABLE_STATE` 同一份白名单，插件侧必须在
# `manifest.data.state` 声明才拿得到（未声明 → PermissionError）。
STATE_ENGINE = "engine_state"
STATE_KILL = "kill_switch"

ALERT_NEAR_PCT = 1.0                  # 预案触发价黄档：距线 <1%
ALERT_PNL_STOP_YELLOW_PCT = 10.0      # 持仓止损距离黄档：<10%
ALERT_PNL_STOP_RED_PCT = 5.0          # 持仓止损距离红档：<5%
ALERT_STALE_SECONDS = 900             # 数据源新鲜度阈值
ALERT_FUTURE_TOLERANCE_SECONDS = 60   # 时间戳未来容差

STATE_ORDER = {"RED": 3, "YELLOW": 2, "GREEN": 1, "UNKNOWN": 0}

LABEL_STALE_TRADING_DAYS = 1          # 标签源（positions.json）陈旧阈值

SEARCH_LIMIT_DEFAULT = 20
SEARCH_LIMIT_MAX = 50

_SIG_SOURCE_CN = {"POOL_OVERLAP": "池内买点", "FIVE_DAY": "五日线", "RESONANCE": "共振",
                  "B1B2B3": "通达信选股", "COMMAND_B": "指令B", "MASTER_DIRECT": "主人直指"}

# ---------------------------------------------------------------- 通配 {name}.json
# 旧端 `/api/{name}.json` 的只读等价（engine/server.py::api_doc 的 `WHITELIST` 分支）。
# 白名单 = **core 的 READABLE_PANEL**（唯一源，本插件不自建第二份名单）；不在其中 → 404。
# 防任意文件读：名字只能以白名单键命中，插件不做任何路径拼接。
_PANEL_JSON_NAMES = frozenset(core_paths.READABLE_PANEL)


def _etf_index(ctx: Any) -> Dict[str, str]:
    """ETF 代码→名称（`ctx.json_read("stock_names")` 的 `etfs` 段：6 位码→名称）。

    2026-11-16 主人报「侧栏搜索搜不到 ETF」：名表把 ETF **单独放 `etfs` 段**
    （1706 只；`names` 段 5582 只全是个股，5/1 开头一只没有），旧实现只遍历 `names`，
    于是 `510300` / `沪深300ETF` 全空。
    """
    reader = getattr(ctx, "json_read", None)
    if not callable(reader):
        return {}
    try:
        data = reader("stock_names")
    except Exception:  # noqa: BLE001 - 名表不可用 → 搜索少召回，不阻断
        return {}
    etfs = data.get("etfs") if isinstance(data, dict) else None
    return etfs if isinstance(etfs, dict) else {}


def _code_hit(token: str, code6: str, full: str) -> bool:
    """代码命中口径（2026-10-28 主人定）：纯数字**至少 3 位**且只按**后 N 位**（代码尾部）匹配。

    · `519` / `0519` → 只命中尾部为这几位数的票（600519、000519…），不再命中 601519 以外的“中间段”；
    · `1` / `51` → 不参与代码匹配（避免大量噪声），只走名称/拼音；
    · 含字母或点（`600519.SH`、`sh600519`）→ 全码子串匹配。
    """
    if not token:
        return False
    if token.isdigit():
        return len(token) >= 3 and code6.endswith(token)
    return token in full


def _text_hit(token: str, low: str, pf: str, pi: str) -> bool:
    """名称/拼音命中口径（2026-10-28 主人定）：**至少 2 个字符**，单字/单字母不搜。

    · `茅` / `m` → 不命中（范围太宽、噪声大）；`茅台` / `mt` → 命中；
    · 纯数字 token 只走代码（见 `_code_hit`），不拿数字去碰名称/拼音。
    """
    if len(token) < 2 or token.isdigit():
        return False
    return (token in low) or (token in pf) or (token in pi)


def _norm_text(s: Any) -> str:
    """搜索归一：NFKC（全角→半角）+ 去掉所有空白 + 小写。

    2026-10-28 主人报「万科」搜不到：「万 科Ａ」名称中间带空格，子串匹配失败。
    归一后再比，名称/代码/拼音三路都用同一口径。
    """
    txt = unicodedata.normalize("NFKC", str(s or ""))
    return re.sub(r"\s+", "", txt).lower()


def _pinyin_map(ctx: Any) -> Dict[str, Dict[str, str]]:
    """名称 → {f: 全拼, i: 首字母}（`ctx.json_read("pinyin_index")`，构建期生成、运行时只读）。

    索引由 `tools/build_pinyin_index.py` 产出（pypinyin 只在构建期用，不装进运行环境）；
    文件缺失/不可读 → 空表，搜索退化为代码+名称，不报错。
    """
    reader = getattr(ctx, "json_read", None)
    if not callable(reader):
        return {}
    try:
        data = reader("pinyin_index")
    except Exception:  # noqa: BLE001 - 索引不可用不阻断搜索
        return {}
    items = data.get("items") if isinstance(data, dict) else None
    return items if isinstance(items, dict) else {}


# ---------------------------------------------------------------- 持仓口径统一
def _holdings_view_rows(pairs: Sequence[Any], quotes: Dict[str, Dict[str, Any]],
                        name_index: Dict[str, str]) -> tuple:
    """统一持仓明细（旧端 `_build_holdings_view` 同列同序）。

    列：代码+名称｜数量｜可卖｜成本｜现价｜盈亏(额)｜盈亏%｜当日收益(额)｜当日盈亏比%
        ｜市值｜仓位占比%｜建仓时间。现价缺失 → 回退成本价并标 `price_source=cost_fallback`
    （**不编造行情**）。
    """
    rows: List[Dict[str, Any]] = []
    mv_total = 0.0
    for code, payload in pairs:
        qty = int(payload.get("qty") or 0)
        avail = payload.get("available_qty")
        avail = int(avail) if avail is not None else qty
        cost = float(payload.get("cost_price") or 0)
        quote = _quote_of(quotes, code)
        has_live = _finite(quote.get("price")) and float(quote.get("price") or 0) > 0
        last = float(quote["price"]) if has_live else cost
        mv = round(qty * last, 2)
        pnl_amt = round((last - cost) * qty, 2)
        pnl_pct = round((last / cost - 1) * 100, 4) if cost else 0.0
        prev = quote.get("prev_close")
        day_amt = day_pct = None
        if has_live and _finite(prev) and float(prev) > 0:
            day_amt = round((last - float(prev)) * qty, 2)
            day_pct = round((last / float(prev) - 1) * 100, 4)
        mv_total += mv
        rows.append({
            "ts_code": code,
            "name": _name_of(payload.get("name"), code, name_index),
            "qty": qty, "available_qty": avail,
            "cost_price": round(cost, 3), "last_price": round(last, 3),
            "price_source": quote.get("source") if has_live else "cost_fallback",
            "quote_asof": quote.get("asof") if has_live else None,
            "pnl_amount": pnl_amt, "pnl_pct": pnl_pct,
            "day_pnl_amount": day_amt, "day_pnl_pct": day_pct,
            "market_value": mv, "weight_pct": None,
            "opened_at": payload.get("opened_at") or payload.get("created_at")
            or payload.get("open_date"),
        })
    for row in rows:
        row["weight_pct"] = round(row["market_value"] / mv_total * 100, 2) if mv_total > 0 else None
    return rows, {"market_value": round(mv_total, 2)}


# ---------------------------------------------------------------- 三门评估
def _data_stale(asof: Any, now_dt: Optional[datetime] = None) -> bool:
    """单门 data_asof 过期判定：缺时间戳=True（无从证明新鲜）；>900s=True；未来>60s=True。"""
    ts = _parse_ts(asof)
    if ts is None:
        return True
    age = ((now_dt or datetime.now()) - ts).total_seconds()
    return age > GATE_DATA_STALE_SECONDS or age < -ALERT_FUTURE_TOLERANCE_SECONDS


def _emotion_gate(limit_up: Any, limit_down: Any) -> Dict[str, Any]:
    """情绪门三态（旧端 `evaluate_emotion_gate` 逐字复刻，绝对阈值口径）。"""
    if not (_finite(limit_up) and _finite(limit_down)):
        return {"state": "UNKNOWN",
                "reason": "intraday.json market_breadth 无涨停/跌停数（快照未产出），不编造"}
    lu, ld = int(limit_up), int(limit_down)
    if lu < GATE_EMOTION_LIMIT_UP_RED or ld > GATE_EMOTION_LIMIT_DOWN_RED:
        return {"state": "RED",
                "reason": f"退潮加速：涨停 {lu}<{GATE_EMOTION_LIMIT_UP_RED} 或 跌停 {ld}>{GATE_EMOTION_LIMIT_DOWN_RED}"}
    if lu >= GATE_EMOTION_LIMIT_UP_GREEN and ld <= GATE_EMOTION_LIMIT_DOWN_GREEN:
        return {"state": "GREEN",
                "reason": f"涨停 {lu}≥{GATE_EMOTION_LIMIT_UP_GREEN} 且跌停 {ld}≤{GATE_EMOTION_LIMIT_DOWN_GREEN}（企稳/强势）"}
    return {"state": "YELLOW",
            "reason": f"涨停 {lu}、跌停 {ld} 均未达红/绿档（介于退潮加速与企稳之间）"}


def _holding_gate_item(price: Optional[float], exit_watch: Any) -> tuple:
    """单持仓纪律线三态（旧端 `evaluate_holding_item`）：武装 STOP_LOSS 最低线为判据。"""
    if not (isinstance(exit_watch, dict) and exit_watch.get("active")):
        return None, []
    levels_raw = exit_watch.get("trigger_levels") or []
    stops = [lv for lv in levels_raw
             if lv.get("level_type") == "STOP_LOSS" and lv.get("armed") and _finite(lv.get("price"))]
    if not stops:
        return None, []
    levels = [{"level_type": lv.get("level_type"), "price": lv.get("price"),
               "armed": bool(lv.get("armed")), "note": lv.get("note")} for lv in levels_raw]
    stop = min(float(lv["price"]) for lv in stops)
    if not _finite(price) or float(price) <= 0:
        return "UNKNOWN", levels
    p = float(price)
    if p <= stop:
        return "RED", levels
    if (p - stop) / stop * 100.0 <= GATE_APPROACH_PCT:
        return "YELLOW", levels
    return "GREEN", levels


def _stop_distance_state(price: Any, stop_price: Any) -> str:
    """持仓距止损距离三态（旧端 `evaluate_stop_distance`）。"""
    if not _finite(price) or not _finite(stop_price) or float(stop_price) <= 0 or float(price) <= 0:
        return "UNKNOWN"
    dist = (float(price) - float(stop_price)) / float(stop_price) * 100.0
    if dist < ALERT_PNL_STOP_RED_PCT:
        return "RED"
    if dist < ALERT_PNL_STOP_YELLOW_PCT:
        return "YELLOW"
    return "GREEN"


def _selection_source(ctx: Any) -> Dict[str, Any]:
    """选股门数据源（旧端 `_selection_gate_source`）：`buy_signal.db::stock_signal` 当日产物。

    当日无产物 → `{date: "", ...}` 如实报「未产出」，**不拿停写的 pool_track 兜底**。
    `asof` = 库文件 mtime（经 `PRAGMA database_list` 拿真实路径，只读 stat）。
    """
    rows: List[Any] = []
    asof = ""
    try:
        conn = ctx.db_read("buy_signal.db")
    except Exception:  # noqa: BLE001 - 库不可用 → 如实报未产出
        return {"date": "", "asof": "", "codes": []}
    try:
        rows = list(conn.execute(
            "SELECT stock, daily_date, daily_sigs, weekly_date, weekly_sigs FROM stock_signal"))
        try:
            for _seq, _name, db_file in conn.execute("PRAGMA database_list"):
                if db_file:
                    asof = datetime.fromtimestamp(os.path.getmtime(db_file)).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:  # noqa: BLE001 - mtime 取不到 → 空（与旧端 OSError 同处理）
            asof = ""
    except Exception:  # noqa: BLE001
        rows = []
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass

    best = ""
    for _s, dd, _ds, wd, _ws in rows:
        for d in (str(dd or ""), str(wd or "")):
            if d > best:
                best = d
    hits: Dict[str, Dict[str, Any]] = {}
    for stock, dd, ds, wd, ws in rows:
        daily = [x.strip() for x in str(ds or "").split(",") if x.strip()]
        weekly = [x.strip() for x in str(ws or "").split(",") if x.strip()]
        if not daily and not weekly:
            continue
        if str(dd or "") != best and str(wd or "") != best:
            continue
        rec = hits.setdefault(str(stock), {"ts_code": str(stock), "name": str(stock), "badges": []})
        for tag in (daily if str(dd or "") == best else []) + (weekly if str(wd or "") == best else []):
            if tag not in rec["badges"]:
                rec["badges"].append(tag)
    if hits:
        name_index = _name_index(ctx)
        for code, rec in hits.items():
            rec["name"] = _name_of(None, code, name_index)
    return {"date": best, "asof": asof, "codes": list(hits.values())}


def build_gates(ctx: Any, quotes_fn=None) -> Dict[str, Any]:
    """三道门（旧端 `build_gates_payload` 逐字段复刻）：`{version,updated_at,gate1,gate2,gate3}`。

    `quotes_fn(codes) → {code: quote}` 可注入（测试零行情 IO）。
    """
    quotes_fn = quotes_fn or (lambda codes: _quotes_for(ctx, codes))
    positions = _panel(ctx, "positions")
    intraday = _panel(ctx, "intraday") or {}
    view = _resolve_holdings(ctx, positions)

    breadth = intraday.get("market_breadth") or {}
    g1_asof = breadth.get("asof")
    g1 = dict(_emotion_gate(breadth.get("limit_up"), breadth.get("limit_down")),
              data_asof=g1_asof, data_stale=_data_stale(g1_asof))

    holdings = view.get("items") or []
    need = [h.get("ts_code") for h in holdings
            if isinstance(h.get("exit_watch"), dict) and h["exit_watch"].get("active") and h.get("ts_code")]
    quotes = quotes_fn(need) if need else {}
    items: List[Dict[str, Any]] = []
    tri: List[str] = []
    for holding in holdings:
        exit_watch = holding.get("exit_watch") or {}
        quote = _quote_of(quotes, holding.get("ts_code"))
        price = float(quote["price"]) if _finite(quote.get("price")) else None
        state, levels = _holding_gate_item(price, exit_watch)
        if state is None:
            continue
        tri.append(state)
        stop = min([float(lv["price"]) for lv in levels
                    if lv["level_type"] == "STOP_LOSS" and lv["armed"]], default=None)
        items.append({
            "ts_code": holding.get("ts_code"), "name": holding.get("name"),
            "price": price, "price_source": quote.get("source") if price is not None else None,
            "stop_price": stop,
            "distance_pct": (round((price - stop) / stop * 100.0, 3)
                             if price is not None and stop else None),
            "state": state, "trigger_levels": levels,
        })
    g2_asof = view.get("source_updated_at")
    g2_stale = _data_stale(g2_asof)
    g2_basis = "updated_at"
    if view.get("trade_mode") == "paper":
        td = view.get("source_trade_date")
        if td:
            g2_stale = str(td).replace("-", "") != datetime.now().strftime("%Y%m%d")
            g2_basis = "trade_date"
    g2 = {"state": _worst(tri), "items": items,
          "data_asof": g2_asof, "data_stale": g2_stale, "data_basis": g2_basis,
          "trade_mode": view.get("trade_mode"), "holdings_source": view.get("source"),
          "holdings_stale": view.get("stale"), "labels_available": view.get("labels_available")}

    selection = _selection_source(ctx)
    sel_date = str(selection.get("date") or "")
    sel_codes = selection.get("codes") or []
    today8 = datetime.now().strftime("%Y%m%d")
    g3_asof = selection.get("asof")
    if not selection or not sel_date:
        g3 = {"state": "UNKNOWN", "reason": "selection 当日产物未产出（无信号库可读）",
              "pool_size": 0, "signals": [], "data_asof": g3_asof, "data_stale": True}
    elif sel_date != today8:
        g3 = {"state": "UNKNOWN", "reason": f"selection 当日产物未产出（库内最新 {sel_date}）",
              "pool_size": 0, "signals": [], "data_asof": g3_asof, "data_stale": True}
    else:
        g3 = {"state": "YELLOW" if sel_codes else "GREEN",
              "reason": (f"当日选股命中 {len(sel_codes)} 只" if sel_codes else "当日选股无命中"),
              "pool_size": len(sel_codes), "signals": sel_codes,
              "data_asof": g3_asof, "data_stale": _data_stale(g3_asof)}
    return {"version": GATES_VERSION, "updated_at": _now(),
            "gate1": dict(g1, name="情绪门"),
            "gate2": dict(g2, name="持仓门"),
            "gate3": dict(g3, name="选股门")}

def build_real_positions(ctx: Any, quotes_fn=None) -> Dict[str, Any]:
    """实盘持仓快照（旧端 `api_real_positions` 同字段）：原样 + `positions_list`。

    - `positions_list` 走统一持仓明细（现价/盈亏%/当日收益/市值/仓位占比/建仓时间）；
    - `market_value_total` 仅在 `positions` 非空时出现（旧端同条件，**空仓不多给键**）；
    - 文件未生成 → 404（前端按「实盘数据待连接」渲染，不误报空仓）。
    """
    data = _panel_or_404(ctx, "real_positions")
    quotes_fn = quotes_fn or (lambda codes: _quotes_for(ctx, codes))
    out = dict(data)
    raw = [p for p in (data.get("positions") or []) if isinstance(p, dict)]
    if raw:
        name_index = _name_index(ctx)
        quotes = quotes_fn([p.get("code") for p in raw])
        pairs = [(p.get("code"), {"name": p.get("name"), "qty": p.get("qty"),
                                  "available_qty": p.get("available_qty"),
                                  "cost_price": p.get("cost_price"),
                                  "opened_at": p.get("opened_at") or p.get("open_date")})
                 for p in raw]
        rows, agg = _holdings_view_rows(pairs, quotes, name_index)
        out["positions_list"] = rows
        out["market_value_total"] = agg["market_value"]
    else:
        out["positions_list"] = []
    return out


# ---------------------------------------------------------------- 全局搜索
def _is_etf(code6: str, suffix: str) -> bool:
    return (suffix == "SH" and code6[:1] == "5") or (suffix == "SZ" and code6[:1] == "1")


def _is_board(code6: str, suffix: str) -> bool:
    return suffix == "SH" and code6[:3] in ("880", "881", "884", "885")


def _search_sectors(ctx: Any, keyword: str, keyword_lower: str, limit: int) -> List[Dict[str, Any]]:
    """板块搜索：`amv_board.db::sector_meta(level,code,name)` 按 代码/名称 命中。

    ⚠ 旧端还支持**拼音首字母/全拼**（pypinyin）。本批不引入新依赖，只做 代码+名称 匹配；
    返回**结构完全相同**（少的是命中的召回面，不是字段），已记录。
    """
    out: List[Dict[str, Any]] = []
    try:
        conn = ctx.db_read("amv_board.db")
    except Exception:  # noqa: BLE001 - 库不可用 → 空结果（不编造）
        return out
    py = _pinyin_map(ctx)
    kw_norm = _norm_text(keyword)
    try:
        for level, code, name in conn.execute("SELECT level, code, name FROM sector_meta"):
            if not name:
                continue
            p = py.get(str(name)) or {}
            if _code_hit(kw_norm, str(code), str(code).lower()) \
                    or _text_hit(kw_norm, _norm_text(name),
                                 str(p.get("f") or ""), str(p.get("i") or "")):
                out.append({"code": code, "name": name, "level": level, "kind": "板块"})
    except Exception:  # noqa: BLE001
        out = []
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    out.sort(key=lambda x: (0 if (str(x["name"]).lower().startswith(keyword_lower)
                                 or str(x["code"]).lower().startswith(keyword_lower)) else 1,
                            len(str(x["name"]))))
    return out[:limit]


def build_search(ctx: Any, q: Any = "", limit: Any = None) -> Dict[str, Any]:
    """全局搜索（旧端 `api_search_all` 同结构）：`{q, stocks:[{code,name,kind}], sectors:[...]}`。

    与任务书略有出入：旧端是 **POST + JSON body**（中文走 query 会乱码），任务书列的是
    `GET ?q=`。这里两个都接（GET 用 query、POST 用 body），响应结构与旧端逐字一致。
    股票源 = `ctx.json_read("stock_names")`（东财全量表 6 位码→名称）。
    """
    keyword = str(q or "").strip().replace("　", " ")
    if not keyword:
        return {"q": "", "stocks": [], "sectors": []}
    keyword_lower = keyword.lower()
    tokens = [_norm_text(t) for t in keyword.split() if t.strip()]
    try:
        limit_n = max(1, min(int(limit or SEARCH_LIMIT_DEFAULT), SEARCH_LIMIT_MAX))
    except (TypeError, ValueError):
        limit_n = SEARCH_LIMIT_DEFAULT

    stocks: List[Dict[str, Any]] = []
    # 2026-11-16：ETF 名表独立成 `etfs` 段，不合并进来就搜不到（`_is_etf` 按号段自动标 kind=ETF）。
    names = dict(_etf_index(ctx))
    names.update(_name_index(ctx))
    py = _pinyin_map(ctx)
    for code6, nm in names.items():
        suffix = _suffix_of(str(code6))
        if suffix is None:
            continue
        label = str(nm or "")
        full = f"{code6}.{suffix}".lower()
        low = _norm_text(label)
        p = py.get(label) or {}
        pf, pi = str(p.get("f") or ""), str(p.get("i") or "")
        # 2026-10-28 主人要模糊搜索：代码后 3 位起 + 名称子串/拼音（≥ 2 字）；多关键词全命中
        if not all(_code_hit(t, str(code6), full) or _text_hit(t, low, pf, pi)
                   for t in tokens):
            continue
        if _is_board(str(code6), suffix):
            kind = "板块"
        elif _is_etf(str(code6), suffix):
            kind = "ETF"
        else:
            kind = "股票"
        stocks.append({"code": f"{code6}.{suffix}", "name": label, "kind": kind})

    def _rank(x: Dict[str, Any]):
        c6 = x["code"][:6]
        nm2 = x["name"]
        nm2_low = _norm_text(nm2)
        head = tokens[0] if tokens else keyword_lower
        p2 = py.get(nm2) or {}
        exact = 0 if (c6 == keyword_lower or nm2_low == _norm_text(keyword_lower)) else 1
        # 数字关键词命中的就是代码后缀：排在名称/拼音命中之前（主人按后 3 位找票的用法）
        code_pref = 0 if (head.isdigit() and len(head) >= 3 and c6.endswith(head)) else 1
        pref = 0 if (c6.endswith(head) or nm2_low.startswith(head)
                     or str(p2.get("i") or "").startswith(head)
                     or str(p2.get("f") or "").startswith(head)) else 1
        # 2026-11-16：ETF 名称后级是厂商名（「沪深300ETF华泰柏」），长度纯噪声——
        # 按长度排会让 10 字的 159xxx 占满 12 条，把主力 510300 挤出可见范围。ETF 不看长度；
        # 另加 kind 权重（股票 > ETF > 板块）：否则搜「银行」时名字带前缀的银行ETF 会把宁波银行等个股全挤掉。
        kind_rank = 0 if x.get("kind") == "股票" else (1 if x.get("kind") == "ETF" else 2)
        return (exact, kind_rank, code_pref, pref,
                0 if x.get("kind") == "ETF" else len(nm2), x["code"])

    stocks.sort(key=_rank)
    stocks = stocks[:limit_n]

    return {"q": keyword, "stocks": stocks,
            "sectors": _search_sectors(ctx, keyword, keyword_lower, limit_n)}

def build_status(ctx: Any) -> Dict[str, Any]:
    """引擎状态徽章（旧端 `api_status` 同字段，逐字段对齐 8800）。

    `{code,label,state,mode,kill_switch_active,kill_reason,trade_mode,updated_at}`
    - 2026-11-07：签收链整体删除（主人拍板），不再输出 `battle_plan_signed`，状态也不再由 sign 派生；
      只剩「急停 / 运行」两态。旧页（/legacy）已同步不再展示签收位。
    - 急停态：`engine/state/kill_switch.json`（旧端 `_load_kill_switch()` 读的同一份文件，
      0.3.0 起经 `ctx.state_json("kill_switch")` 可读）；该文件读不到 → 退
      `dashboard.json::engine.kill_switch`（同源快照，`_refresh_dashboard` 急停后即时重建）。
    - `trade_mode`：`engine_state.json` 的 `trade_mode`；文件缺失/读不到 → `"live"`。
    """
    dashboard = _panel(ctx, "dashboard") or {}
    engine = dashboard.get("engine") or {}
    kill = engine.get("kill_switch") or {}

    state_doc = _state(ctx, STATE_ENGINE)
    kill_doc = _state(ctx, STATE_KILL)
    if kill_doc is not None:
        kill_active = bool(kill_doc.get("active"))
        kill_reason = kill_doc.get("reason")
    else:
        kill_active = bool(kill.get("active"))
        kill_reason = kill.get("reason")
    trade_mode = (state_doc or {}).get("trade_mode", "live")
    if kill_active:
        code, label = "FROZEN", "已急停"
    else:
        code, label = "RUNNING", "运行中"
    return {
        "code": code,
        "label": label,
        "state": "FROZEN" if kill_active else "ARMED",
        "mode": "ARMED",
        "kill_switch_active": kill_active,
        "kill_reason": kill_reason,
        "trade_mode": trade_mode,
        "updated_at": _now(),
    }

def _collect_literal_paths(routes: Any, prefix: str, out: set) -> None:
    """递归收集一组路由里的**字面路径**（不含 `{}` 参数），带上 include 前缀。

    兼容 FastAPI 两种布局：旧版 `include_router` 把子路由拍平进 `app.routes`；
    ersion ≥0.140 用 `_IncludedRouter` 嵌套包装（`original_router` + `include_context.prefix`）。
    两种都走得到。拿不准时宁可少收集（退化为「通配自接」，不会误让路）。
    """
    for route in routes or ():
        child = getattr(route, "original_router", None)
        if child is not None:
            ctx = getattr(route, "include_context", None)
            sub = getattr(ctx, "prefix", "") or ""
            _collect_literal_paths(getattr(child, "routes", None), prefix + sub, out)
            continue
        path = getattr(route, "path", None)
        if isinstance(path, str) and path and "{" not in path:
            out.add(prefix + path)


def shadow_aware_route_class() -> type:
    """为通配路由生成一个「让路」的 APIRoute 子类。

    **为什么需要这层**（真实风险，已实测）：compat 按目录名排序**先于** compat_sector /
    compat_watchlist / concept / ops / review 加载，而它们都是 `mount="root"` 的
    `/api/<名>.json` 具体路由。FastAPI 按注册顺序匹配 ⇒ 若 compat 的 `/{name}.json`
    先注册，就会把 `/api/sector_card.json` 抢走（实测：返回通配体自己的 404）。

    所以不靠「注册顺序」硬碰，改为**运行期让路**：通配先匹配，若发现同一应用里存在一条
    **字面路径完全相同**的具体路由，就返回 `Match.NONE` 把自己让出去，让 starlette
    继续往后找。效果等价于「具体路由在前」，且以后新加插件不需要回来改 compat。

    代价：每个请求一次字面路径集合查表（集合按 app 缓存一次，不重建）。
    """

    class _WildcardRoute(APIRoute):
        # id(app) → (app, 字面路径集合)。存 app 引用是为了防 **id 复用**：
        # 旧 app 被回收后新 app 可能拿到同一个 id，只看 id 会读到别人的路径集。
        _literal_cache: Dict[int, Tuple[Any, frozenset]] = {}

        def _app_literals(self, app: Any) -> frozenset:
            key = id(app)
            hit = self._literal_cache.get(key)
            if hit is not None and hit[0] is app:
                return hit[1]
            out: set = set()
            with contextlib.suppress(Exception):
                _collect_literal_paths(getattr(getattr(app, "router", None), "routes", None),
                                       "", out)
            frozen = frozenset(out)
            self._literal_cache[key] = (app, frozen)
            return frozen

        def matches(self, scope):
            match, child = super().matches(scope)
            if match is Match.NONE:
                return match, child
            path = scope.get("path", "")
            app = scope.get("app")
            if app is None:
                return match, child
            # 自己这条路径含 `{name}`，不会被收进字面集合，所以不用排除自己
            if path in self._app_literals(app):
                return Match.NONE, {}
            return match, child

    return _WildcardRoute


def register_wildcard(router: APIRouter, ctx: Any) -> None:
    """注册 `/api/{name}.json` 通配（旧端 `engine/server.py::api_doc` 的只读等价）。

    旧端只在 `WHITELIST` 里直读 `data/panel/<name>.json`；新版把白名单统一到 core 的
    `paths.READABLE_PANEL`（唯一源，本插件不自建第二份名单）。
    安全边界：名字必须以白名单键命中，插件**不做任何路径拼接** ⇒ 不可能任意文件读
    （`../../x` / `C:/x` 这类名字根本不在白名单，直接 404）。
    """

    def panel_json_wildcard(name: str) -> Any:
        if name not in _PANEL_JSON_NAMES:
            raise HTTPException(status_code=404, detail="未知文档 %s" % name)
        getter = getattr(ctx, "panel_json", None)
        if not callable(getter):
            raise HTTPException(status_code=500, detail="ctx.panel_json 不可用")
        try:
            return getter(name)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="无数据：%s（%s）" % (name, exc))
        except PermissionError as exc:
            # 名字在 core 白名单、但没在本插件 manifest 声明 → 如实 404，不装 200
            raise HTTPException(status_code=404,
                                detail="无数据：%s（未在 compat 清单声明：%s）" % (name, exc))
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail="%s 读取失败：%s" % (name, exc))

    router.add_api_route("/{name}.json", panel_json_wildcard, methods=["GET"],
                         include_in_schema=False,
                         route_class_override=shadow_aware_route_class())

def register_root(ctx: Any) -> APIRouter:
    """根路径兼容入口（manifest backend.root_entry='register_root' ⇒ 挂到 /api）。"""
    router = APIRouter()

    @router.get("/dashboard.json")
    def dashboard_json() -> Dict[str, Any]:
        return _panel_or_404(ctx, "dashboard")

    @router.get("/battle_plan.json")
    def battle_plan_json() -> Dict[str, Any]:
        return _panel_or_404(ctx, "battle_plan")

    @router.get("/shell/status")
    def shell_status() -> Dict[str, Any]:
        st = build_status(ctx)
        ts = st.get("updated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            clock = ctx.trade_clock.status()
        except Exception:  # noqa: BLE001
            clock = {}
        return {"panel_up": True, "engine": st, "ts": ts, "data_clock": clock}

    @router.get("/shell/version")
    def shell_version() -> Dict[str, Any]:
        return {"v": _SHELL_VERSION}

    @router.post("/shell/search")
    def shell_search(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        return build_search(ctx, q=payload.get("q"), limit=payload.get("limit"))

    @router.get("/positions.json")
    def positions_json() -> Dict[str, Any]:
        doc = _panel_or_404(ctx, "positions")
        if doc.get("holdings"):
            ts = _parse_ts(doc.get("updated_at")) or _parse_ts(doc.get("date"))
            if ts is None or (datetime.now() - ts).total_seconds() > 14 * 86400:
                return {
                    **doc,
                    "holdings": [],
                    "stale": True,
                    "stale_notice": "positions.json 已长期停更，持仓数据缺失（不展示过期持仓）",
                }
        return doc

    @router.get("/gates")
    def gates() -> Dict[str, Any]:
        return build_gates(ctx)

    @router.get("/status")
    def status() -> Dict[str, Any]:
        return build_status(ctx)

    @router.get("/real_positions")
    def real_positions() -> Dict[str, Any]:
        return build_real_positions(ctx)

    @router.get("/search/all")
    def search_all(q: str = Query(default=""), limit: Optional[int] = Query(default=None)) -> Dict[str, Any]:
        return build_search(ctx, q=q, limit=limit)

    @router.post("/search/all")
    def search_all_post(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        return build_search(ctx, q=payload.get("q"), limit=payload.get("limit"))

    # 通配 `/api/{name}.json` 必须最后注册
    register_wildcard(router, ctx)

    return router
