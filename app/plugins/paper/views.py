# -*- coding: utf-8 -*-
"""paper 插件的**纯装配**层：账户 / 账本 / 买卖点三个视图。

【为什么单独一个文件】`backend.py` 只做 HTTP 参数校验与「调哪个 service 方法」，
真正决定「一个字段叫什么、怎么算」的代码放这里，两类东西分开：

- `backend.py` → 取数（svc.xxx()）+ 抛 HTTPException；
- `views.py`   → 纯函数：输入是**已经取好的**账本/报价/名称表，输出是对外的 JSON。

这样视图可以脱离 HTTP、脱离 service 单测（本文件不 import 任何 app.core 模块，
不读文件、不连库、不碰行情，只做算术与改名）。

【口径来源】旧 8800 `engine/server.py`：
- `_build_holdings_view`（持仓明细列规范，见 `_vendor_src/quote5_reference.py`）；
- `api_paper_account`（3821-3833）；
- `api_ledger` paper 分支（4290-4301）；
- `_conds_expiring` / `_book_extras`（判据与键名逐字，只把 `common.names` 换成传入的
  `names` 字典，`_order_service()` 换成调用方传进来的 orders/conditions 列表）；
- `build_trades_payload` 的**纸面部分**（9753-10018）。

【不在本文件】不判断交易时段、不写账本、不下单——那是 `app/core/paper/` 的事。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.shared.plugin_kit import load_sibling_module
from app.shared.values import is_finite as finite, now_str as _now_str

_tv = load_sibling_module(__file__, __package__ or "", "paper", "trades_view")

TRADES_DAYS_MIN, TRADES_DAYS_MAX = _tv.TRADES_DAYS_MIN, _tv.TRADES_DAYS_MAX
TRADES_VERSION = _tv.TRADES_VERSION
trade_hhmm = _tv.trade_hhmm
trade_date8 = _tv.trade_date8
paper_date8 = _tv.paper_date8
valid_cost = _tv.valid_cost
build_trades_payload = _tv.build_trades_payload

# ---------------------------------------------------------------- 常量（照旧端）

# 第二本账「流水记录」固定上限（旧端 `_book_extras` 的 HIST_MAX，防前端一次画几千行）
HIST_MAX = 50
# 活跃单最多下发 20 条（旧端同）
ACTIVE_MAX = 20

# 旧端状态中文表（逐字）
STATUS_CN: Dict[str, str] = {
    "REPORTED": "挂单", "PARTIAL": "部成", "FILLED": "已成",
    "CANCELLED": "已撤", "REJECTED": "已拒",
    "TRIGGERED": "已触发", "EXPIRED": "已过期", "FAILED": "触发失败",
}

# 单笔软上限比例（纸面总资产 × 10%；旧端 `api_paper_account` 的 single_order_cap）
SINGLE_ORDER_CAP_RATIO = 0.10

# 临期条件单阈值（旧端 `_conds_expiring`：剩 ≤3 天上仪表盘）
EXPIRING_DAYS = 3


# ---------------------------------------------------------------- 基础工具


def num(value: Any, default: Optional[float] = 0.0) -> Optional[float]:
    """宽容转 float；非有限数或不可转 → default。"""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    return f if finite(f) else default


def name_or_code(raw_name: Any, code: Any) -> str:
    """名称清洗（旧端 `_name_or_code`）：空/乱码（含 ? 或替换符）→ 回退代码。"""
    s = str(raw_name or "").strip()
    if (not s) or ("?" in s) or ("\ufffd" in s):
        return str(code or "")
    return s


def resolve_name(raw_name: Any, code: Any, names: Optional[Dict[str, str]]) -> str:
    """名称统一出口（旧端 `_resolve_name_or_code`）：显式名 → 名称表 → 回退代码。

    `names` 是 `stock_names`（`{6 位代码: 名称}`）。旧端还会问 `common.names`，
    本插件只能读 `ctx.json_read("stock_names")`，取不到就用代码，**不编造**。
    显式名先过 `name_or_code` 清洗：账本里的乱码（`?`/替换符）不许直接下发。
    """
    explicit = name_or_code(raw_name, "")
    if explicit:
        return explicit
    table = names or {}
    body = str(code or "").split(".")[0]
    hit = table.get(str(code or "")) or table.get(body)
    if hit:
        return str(hit)
    return str(code or "")


def resolve_name_table_first(raw_name: Any, code: Any, names: Optional[Dict[str, str]]) -> str:
    """名称解析（**名称表优先**）：旧端 `_book_extras` / `_conds_expiring` 用的是
    `names.get(code) or _name_or_code(name, code)` —— 顺序与持仓视图相反，别混用。

    账本里存的名称可能过期（改名/乱码），名称表是当日全量表，所以这两个视图先查表。
    """
    table = names or {}
    body = str(code or "").split(".")[0]
    hit = table.get(str(code or "")) or table.get(body)
    if hit:
        return str(hit)
    return name_or_code(raw_name, code)


def quote_records(raw_quotes: Optional[Dict[str, Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    """`svc.quote_map()` 的行情 → 估值视图要的形状 `{price, prev_close, source, asof}`。

    口径（任务书 §5.8）：`price = last`、`prev_close = pre_close`；
    `source` 取 quote 的 `src`（feed 标 `qmt` / `eltdx`），`asof` 取 `quote_time`。
    价格非正/缺失的票**不出现**（调用方按「拿不到价」处理，回退成本价并标 price_source）。
    """
    out: Dict[str, Dict[str, Any]] = {}
    for code, q in (raw_quotes or {}).items():
        if not isinstance(q, dict):
            continue
        price = num(q.get("last"), None)  # type: ignore[arg-type]
        if price is None or float(price) <= 0:
            continue
        prev = num(q.get("pre_close"), None)  # type: ignore[arg-type]
        out[str(code)] = {
            "price": float(price),
            "prev_close": (float(prev) if prev is not None and float(prev) > 0 else None),
            "source": str(q.get("src") or "quote"),
            "asof": q.get("quote_time"),
        }
    return out


# ---------------------------------------------------------------- 1. 持仓明细视图


def _aggregate_today_trades(
    trades_all: Optional[Sequence[Dict[str, Any]]],
    today8: str,
) -> Tuple[Dict[str, int], Dict[str, float], Dict[str, int], Dict[str, float]]:
    """按当日已成交（FILLED/PARTIAL）汇总各标的买入量/买入含费成本与卖出量/卖出净回款。"""
    bought_qty: Dict[str, int] = {}
    bought_cost: Dict[str, float] = {}
    sold_qty: Dict[str, int] = {}
    sold_net: Dict[str, float] = {}
    for t in trades_all or []:
        if not isinstance(t, dict):
            continue
        if str(t.get("status") or "") not in ("FILLED", "PARTIAL"):
            continue
        if str(t.get("created_at") or "")[:10].replace("-", "") != today8:
            continue
        code = str(t.get("ts_code") or "")
        if not code:
            continue
        fq = int(t.get("filled_qty") or 0)
        if fq <= 0:
            continue
        fp = num(t.get("filled_price")) or 0.0
        fee = num(t.get("fee")) or 0.0
        if str(t.get("side") or "").upper() == "BUY":
            bought_qty[code] = bought_qty.get(code, 0) + fq
            if fp > 0:
                bought_cost[code] = bought_cost.get(code, 0.0) + fq * fp + fee
        else:
            sold_qty[code] = sold_qty.get(code, 0) + fq
            if fp > 0:
                sold_net[code] = sold_net.get(code, 0.0) + fq * fp - fee
    return bought_qty, bought_cost, sold_qty, sold_net


def _calc_position_day_pnl(
    qty: int,
    cost: float,
    price: float,
    has_live: bool,
    prev_close: Any,
    b_qty: int,
    b_cost: float,
    s_qty: int,
    s_net: float,
    *,
    pos_today_bought: int = 0,
    pct_digits: int = 2,
) -> Tuple[Optional[float], Optional[float]]:
    """计算单只持仓当日盈亏（区分隔夜底仓按昨收与当日新买按实际买入成本）。"""
    if not has_live or qty <= 0:
        return None, None
    if b_qty == 0 and b_cost == 0.0 and pos_today_bought >= qty and s_qty == 0:
        b_qty = qty
        b_cost = cost * qty
    prev_qty = max(0, qty - b_qty + s_qty)
    if prev_qty == 0 and s_qty == 0:
        day_amt = round((price - cost) * qty, 2)
        day_pct = round((price / cost - 1) * 100, pct_digits) if cost > 0 else 0.0
        return day_amt, day_pct
    if prev_qty == 0 and s_qty > 0:
        base = b_cost if b_cost > 0 else (cost * (qty + s_qty))
        day_amt = round(qty * price + s_net - base, 2)
        day_pct = round(day_amt / base * 100, pct_digits) if base > 0 else None
        return day_amt, day_pct
    if not (finite(prev_close) and float(prev_close) > 0):
        return None, None
    prev_f = float(prev_close)
    if b_qty == 0 and s_qty == 0:
        return round((price - prev_f) * qty, 2), round((price / prev_f - 1) * 100, pct_digits)
    eff_b_cost = b_cost if b_cost > 0 else (b_qty * cost)
    base = prev_qty * prev_f + eff_b_cost
    day_amt = round((qty * price + s_net) - base, 2)
    day_pct = round(day_amt / base * 100, pct_digits) if base > 0 else None
    return day_amt, day_pct


def _trade_fill_hms(trade: Dict[str, Any]) -> str:
    """成交流水展示时间：优先取 matched_bar 的 HH:MM:SS，缺失回退 created_at。"""
    mb = str(trade.get("matched_bar") or "").strip()
    if len(mb) >= 19 and mb[13:14] == ":" and mb[16:17] == ":":
        return mb[11:19]
    if len(mb) == 8 and mb[2:3] == ":" and mb[5:6] == ":":
        return mb
    return str(trade.get("created_at") or "")[11:]


def build_holdings_view(
    positions: Iterable[Tuple[str, Dict[str, Any]]],
    quotes: Optional[Dict[str, Dict[str, Any]]],
    names: Optional[Dict[str, str]],
    *,
    trades_all: Optional[Sequence[Dict[str, Any]]] = None,
    today8: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, float]]:
    """统一持仓明细视图（旧端 `_build_holdings_view` 移植版）。

    列口径（主人 2026-09-11 定）：代码+名称｜数量｜可卖｜成本｜现价｜盈亏(额)｜盈亏%｜
    当日收益(额)｜当日盈亏比%｜市值｜仓位占比%｜建仓时间。

    数据口径：现价/当日盈亏来自 quotes（缺失 → 回退成本价并标注 `cost_fallback`，
    **不编造**）；仓位占比 = 个股市值 ÷ 持仓总市值（非总资产）。

    返回 `(rows, {"market_value": ...})`；rows 里每个字段都已定值（缺失为 None，
    前端显示 —）。
    """
    rows: List[Dict[str, Any]] = []
    mv_total = 0.0
    qmap = quotes or {}
    d8 = today8 or _now_str()[:10].replace("-", "")
    b_qty_map, b_cost_map, s_qty_map, s_net_map = _aggregate_today_trades(trades_all, d8)
    for code, p in positions:
        p = p if isinstance(p, dict) else {}
        qty = int(p.get("qty") or 0)
        avail = p.get("available_qty")
        avail = int(avail) if avail is not None else qty
        cost = num(p.get("cost_price"))
        q = qmap.get(code) or qmap.get(str(code).split(".")[0]) or {}
        has_live = finite(q.get("price")) and float(q.get("price")) > 0
        last = float(q["price"]) if has_live else cost
        mv = round(qty * last, 2)
        pnl_amt = round((last - cost) * qty, 2)
        pnl_pct = round((last / cost - 1) * 100, 4) if cost else 0.0
        day_amt, day_pct = _calc_position_day_pnl(
            qty, cost, last, has_live, q.get("prev_close"),
            b_qty_map.get(code, 0), b_cost_map.get(code, 0.0),
            s_qty_map.get(code, 0), s_net_map.get(code, 0.0),
            pos_today_bought=int(p.get("today_bought") or 0),
            pct_digits=4,
        )
        mv_total += mv
        rows.append({
            "ts_code": code,
            "name": resolve_name(p.get("name"), code, names),
            "qty": qty, "available_qty": avail,
            "cost_price": round(cost, 3), "last_price": round(last, 3),
            "price_source": (q.get("source") if has_live else "cost_fallback"),
            "quote_asof": (q.get("asof") if has_live else None),
            "pnl_amount": pnl_amt, "pnl_pct": pnl_pct,
            "day_pnl_amount": day_amt, "day_pnl_pct": day_pct,
            "market_value": mv,
            "weight_pct": None,       # 占持仓总市值比，汇总后回填
            "opened_at": (p.get("opened_at") or p.get("created_at") or p.get("open_date")),
        })
    for r in rows:                    # 回填仓位占比
        r["weight_pct"] = round(r["market_value"] / mv_total * 100, 2) if mv_total > 0 else None
    return rows, {"market_value": round(mv_total, 2)}


# ---------------------------------------------------------------- 2. /api/paper_account


def build_paper_account(
    acct: Dict[str, Any],
    positions: Iterable[Tuple[str, Dict[str, Any]]],
    quotes: Optional[Dict[str, Dict[str, Any]]],
    names: Optional[Dict[str, str]],
    now: Optional[str] = None,
    *,
    trades_all: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """纸面独立账本视图（旧端 `api_paper_account` 逐键）。

    `out = dict(acct)`（原样带出账本顶层键）+ `account{8 键}` + `positions_list`。

    `account` 与 dashboard.json 的 account 同构（`total_asset/available_cash/market_value/
    frozen_cash/unrealized_pnl/single_order_cap/cash_reserve_pct/updated_at`），
    前端纸面视图与实盘卡片才能逐字段对齐。

    `frozen_cash` 这里恒 0.0（旧端口径）：挂单冻结在 `/api/ledger` 里体现，
    两个端点分工与旧端一致，不做「顺手改口径」。
    """
    today8 = (now or _now_str())[:10].replace("-", "")
    rows, agg = build_holdings_view(positions, quotes, names, trades_all=trades_all, today8=today8)
    cash = num(acct.get("cash"))
    total = round(cash + agg["market_value"], 2)
    upnl_total = sum(r["pnl_amount"] for r in rows)
    single = round(total * SINGLE_ORDER_CAP_RATIO, 2)
    out: Dict[str, Any] = dict(acct)
    out["account"] = {
        "total_asset": total,
        "available_cash": round(cash, 2),
        "market_value": round(agg["market_value"], 2),
        "frozen_cash": 0.0,
        "unrealized_pnl": round(upnl_total, 2),
        "single_order_cap": single,
        "cash_reserve_pct": round(cash / total * 100, 1) if total else 0.0,
        "updated_at": acct.get("updated_at") or now or _now_str(),
    }
    out["positions_list"] = rows
    return out


# ---------------------------------------------------------------- 3. /api/ledger（paper）


def conds_expiring(
    conditions: Sequence[Dict[str, Any]],
    names: Optional[Dict[str, str]],
    threshold: int = EXPIRING_DAYS,
) -> List[Dict[str, Any]]:
    """即将到期的活跃条件单（旧端 `_conds_expiring` 简化版）：剩 ≤3 天就上仪表盘警示。

    `days_left` 由 core 的 `list_conditions()` 现算（不靠建单时的日快照），
    这里只做过滤与形状转换。
    """
    out: List[Dict[str, Any]] = []
    for c in conditions or []:
        if not isinstance(c, dict):
            continue
        if str(c.get("status") or "") != "ACTIVE":
            continue          # 旧端 _conds_expiring 只列 ACTIVE，已撤/已过期不警示
        d = c.get("days_left")
        if d is None:
            continue
        try:
            days = int(d)
        except (TypeError, ValueError):
            continue
        if days > threshold:
            continue
        out.append({
            "cond_id": c.get("cond_id"), "code": c.get("code"),
            "name": resolve_name_table_first(c.get("name"), c.get("code"), names),
            "type": c.get("type"), "label": c.get("label"),
            "days_left": days, "long_term": bool(c.get("long_term")),
            "trigger": (c.get("trigger") or {}).get("price"),
        })
    out.sort(key=lambda x: x["days_left"])
    return out


def book_extras(
    orders: Sequence[Dict[str, Any]],
    conditions: Sequence[Dict[str, Any]],
    names: Optional[Dict[str, str]],
    today8: str,
) -> Dict[str, Any]:
    """第二本账（旧端 `_book_extras`）：活跃单 / 流水记录。

    活跃单 = 挂着未成交的委托 + 监控中的条件单（混在一起，靠 `kind` 区分）；
    流水记录 = 已终态的委托与条件单，按时间倒序，固定上限 50 条防爆。
    """
    out: Dict[str, Any] = {"active": [], "history": [], "hist_max": HIST_MAX, "hist_total": 0}
    try:
        for o in orders or []:
            if not isinstance(o, dict):
                continue
            code = o.get("ts_code") or o.get("code") or ""
            raw = str(o.get("status") or "")
            t = str(o.get("created_at") or o.get("time") or "")
            rec = {
                "kind": "order",
                "id": o.get("paper_order_id") or o.get("order_id") or "",
                "time": (t[11:19] if len(t) >= 19 else t),
                "code": code,
                "name": resolve_name_table_first(o.get("name"), code, names),
                "side": str(o.get("side") or "").upper(),
                "price": num(o.get("limit_price") or o.get("filled_price"), None),  # type: ignore[arg-type]
                "qty": int(o.get("qty") or 0), "filled": int(o.get("filled_qty") or 0),
                "status": STATUS_CN.get(raw, raw), "raw_status": raw,
            }
            (out["active"] if raw in ("REPORTED", "PARTIAL") else out["history"]).append(rec)
        for c in conditions or []:
            if not isinstance(c, dict):
                continue
            raw = str(c.get("status") or "")
            tri = c.get("trigger") or {}
            t = str(c.get("created_at") or c.get("closed_at") or "")
            rec = {
                "kind": "cond", "id": c.get("cond_id"),
                "time": (t[11:19] if len(t) >= 19 else t),
                "code": c.get("code"),
                "name": resolve_name_table_first(c.get("name"), c.get("code"), names),
                "label": c.get("label") or c.get("type"),
                "price": num(tri.get("price") or tri.get("pct") or tri.get("at"), None),  # type: ignore[arg-type]
                "qty": int(c.get("qty") or 0),
                "status": ("监控中" + ("·T+1" if c.get("t1_locked") else "")) if raw == "ACTIVE"
                          else STATUS_CN.get(raw, raw),
                "raw_status": raw,
                "days_left": c.get("days_left"), "expiring": bool(c.get("expiring")),
            }
            if raw == "ACTIVE":
                out["active"].append(rec)
            elif str(c.get("closed_at") or c.get("created_at") or "")[:10].replace("-", "") == today8:
                out["history"].append(rec)       # 终态只看当天
        out["history"].sort(key=lambda x: x["time"], reverse=True)
        out["hist_total"] = len(out["history"])
        out["history"] = out["history"][:HIST_MAX]
        out["active"] = out["active"][:ACTIVE_MAX]
    except Exception:  # noqa: BLE001 - 账本附属信息坏了不影响主数据（旧端同）
        pass
    return out


def build_ledger(
    acct: Dict[str, Any],
    trades_all: Sequence[Dict[str, Any]],
    conditions: Sequence[Dict[str, Any]],
    orders: Sequence[Dict[str, Any]],
    quotes: Optional[Dict[str, Dict[str, Any]]],
    names: Optional[Dict[str, str]],
    frozen_cash: float = 0.0,
    frozen_by_code: Optional[Dict[str, int]] = None,
    now: Optional[str] = None,
) -> Dict[str, Any]:
    """账本视图（旧端 `api_ledger` 的 paper 分支逐字移植）。

    - 冻结：`frozen_cash` / `frozen_by_code` 由调用方从 core 的 `svc.frozen_cash()` /
      `svc.frozen_qty(code)` 取（直接读 service 方法比再解析 freeze 文件稳）；
    - T+1：可卖 = 持仓 − 当日买入（以当日成交推算，账本字段只作交叉校验，逐字照旧）；
    - 价格：拿不到就用成本价并标 `price_source=cost_fallback`，**不编造**；
    - `account` 固定 10 个键（`LEDGER_ACCOUNT_KEYS`），顺序与旧端一致。
    """
    today8 = (now or _now_str())[:10].replace("-", "")
    qmap = quotes or {}
    frozen_map = frozen_by_code or {}

    def _nm(code: Any, fallback: Any = "") -> str:
        table = names or {}
        return (table.get(str(code or "")) or table.get(str(code or "").split(".")[0])
                or str(fallback or "") or str(code or ""))

    # 当日买/卖量及含费现金流（只认已成交：FILLED/PARTIAL）
    bought, bought_cost, sold, sold_net = _aggregate_today_trades(trades_all, today8)

    cash = num(acct.get("cash"))
    rows: List[Dict[str, Any]] = []
    mv_total = 0.0
    pnl_total = 0.0
    day_total = 0.0
    held_codes = set()
    for code, p in (acct.get("positions") or {}).items():
        p = p if isinstance(p, dict) else {}
        qty = int(p.get("qty") or 0)
        if qty <= 0:
            continue
        held_codes.add(code)
        cost = num(p.get("cost_price"))
        q = qmap.get(code) or qmap.get(str(code).split(".")[0]) or {}
        has_live = finite(q.get("price")) and float(q.get("price")) > 0
        price = float(q["price"]) if has_live else cost
        # T+1：可卖 = 持仓 − 当日买入 − 挂单冻结；账本 today_bought 只作上限交叉校验
        avail = max(0, qty - int(bought.get(code, 0)))
        if p.get("today_bought") is not None:
            avail = min(avail, max(0, qty - int(p.get("today_bought") or 0)))
        avail = max(0, avail - int(frozen_map.get(code, 0)))
        mv = round(qty * price, 2)
        pnl = round((price - cost) * qty, 2)
        day, day_pct = _calc_position_day_pnl(
            qty, cost, price, has_live, q.get("prev_close"),
            int(bought.get(code, 0)), bought_cost.get(code, 0.0),
            int(sold.get(code, 0)), sold_net.get(code, 0.0),
            pos_today_bought=int(p.get("today_bought") or 0),
            pct_digits=2,
        )
        mv_total += mv
        pnl_total += pnl
        day_total += day or 0.0
        rows.append({
            "code": code, "name": _nm(code, p.get("name") or ""),
            "qty": qty, "available_qty": max(0, avail),
            "frozen_qty": int(frozen_map.get(code, 0)),
            "cost_price": round(cost, 4), "price": round(price, 3),
            "price_source": q.get("source") or ("cost_fallback" if not q else "quote"),
            "pnl": pnl,
            "pnl_pct": round((price / cost - 1) * 100, 2) if cost else 0.0,
            "day_pnl": day,
            "day_pnl_pct": day_pct,
            "market_value": mv, "weight_pct": None,
            "bought_today": int(bought.get(code, 0)),
            "sold_today": int(sold.get(code, 0)),
            "mode": "paper",
        })
    # 当日已全部清仓标的的当日实现盈亏也并入账户 day_pnl
    for code, s_q in sold.items():
        if code in held_codes or s_q <= 0:
            continue
        b_q = int(bought.get(code, 0))
        b_c = bought_cost.get(code, 0.0)
        s_n = sold_net.get(code, 0.0)
        prev_qty_closed = max(0, s_q - b_q)
        if prev_qty_closed == 0:
            if b_c > 0:
                day_total += round(s_n - b_c, 2)
        else:
            qc = qmap.get(code) or qmap.get(str(code).split(".")[0]) or {}
            prev_c = num(qc.get("prev_close")) or 0.0
            if prev_c > 0:
                day_total += round(s_n - (prev_qty_closed * prev_c + b_c), 2)
    for r in rows:
        r["weight_pct"] = round(r["market_value"] / mv_total * 100, 2) if mv_total > 0 else None

    # 当日成交（只认 FILLED/PARTIAL，按时间倒序）
    trades: List[Dict[str, Any]] = []
    for t in trades_all or []:
        if not isinstance(t, dict) or str(t.get("status")) not in ("FILLED", "PARTIAL"):
            continue
        if str(t.get("created_at") or "")[:10].replace("-", "") != today8:
            continue
        qty = int(t.get("filled_qty") or 0)
        price = num(t.get("filled_price"))
        trades.append({"time": _trade_fill_hms(t), "code": t.get("ts_code"),
                       "name": _nm(t.get("ts_code"), t.get("name") or ""),
                       "side": t.get("side"), "price": price,
                       "qty": qty, "amount": round(price * qty, 2),
                       "fee": num(t.get("fee")), "mode": "paper"})
    trades.sort(key=lambda x: x["time"], reverse=True)

    total = round(cash + mv_total, 2)
    return {
        "ok": True, "mode": "paper", "asof": now or _now_str(),
        "account": {
            "total_asset": total, "cash": round(cash, 2),
            "available_cash": round(max(0.0, cash - num(frozen_cash)), 2),
            "frozen_cash": round(num(frozen_cash), 2),
            "market_value": round(mv_total, 2),
            "position_pnl": round(pnl_total, 2),
            "position_pnl_pct": (round(pnl_total / (total - pnl_total) * 100, 2)
                                 if total - pnl_total else 0.0),
            "day_pnl": round(day_total, 2),
            "day_pnl_pct": (round(day_total / (total - day_total) * 100, 2)
                            if total - day_total else 0.0),
            "cash_ratio": round(cash / total * 100, 2) if total else 0.0,
        },
        "positions": rows, "trades": trades,
        "conds_expiring": conds_expiring(conditions, names),
        "book": book_extras(orders, conditions, names, today8),
    }
