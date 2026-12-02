# -*- coding: utf-8 -*-
"""打分引擎 · 六个因子的取数层（每维一个入口，缺源就明说）

职责
    把「六个因子各自从哪儿取数、取不到退到哪儿」收在一个文件里。每个因子统一返回
    `FactorResult`：一张「子项 → {代码: 原始值}」的表 + 每个子项是正向还是反向打分 +
    这条因子的口径台账。上层 compose 不关心数据来自哪个库。

设计初心
    1. **六维一个都不许删**：没有 AMV 引擎就给成交额份额替代，没有 track_pool 就走 eltdx
       日线，财务库没有就整维跳过（不编 ROE）。删维 = 把六维模型偷偷换成别的模型。
    2. **降级必须留痕**：每一维走的是 primary / substitute / missing 哪条路都写进
       FactorStatus，最后汇总成 `meta.caliber`。降级不是错误，隐瞒降级才是。
    3. **只读**：所有 sqlite 连接一律 `mode=ro`。这个工具可能被指向生产 data 目录，
       写坏一张表就是生产事故。

字段口径（与生产版逐式一致；改这里等于改口径，先想清楚）
    · 资金：`AMV 占全市场比重` 的 w 日变化量；替代口径 = `成交额占全市场比重` 的 w 日变化量
    · 板块：板块温度（钱/价/权重变化三项层内百分位等权）→ 替代 = 板块指数当日涨跌幅
    · 趋势：MA5>MA20、MA20>MA60 各 50 分 + 20 日相对沪深300 超额（%）
    · 量价：20 日平均换手率（取负）+ 5/60 日量比
    · 估值：PE-TTM、PB 横截面（取负）；亏损或净资产为负 → 缺项，不是 0
    · 质量：ROE、净利同比（PIT：公告日 ≤ asof 的最新报告期）

上下游
    上游：`--data-dir` 下的 amv_board.db / ths_board.db / ths_index.db / track_pool.db /
          panel/sector_temp_latest.json + eltdx（可选）+ 腾讯行情（可选）
    下游：compose.py（百分位与合成）、score_engine.py（日志与摘要）
"""
from __future__ import annotations

import bisect
import json
import sqlite3
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .caliber import MODE_MISSING, MODE_PRIMARY, MODE_SUBSTITUTE, FactorStatus, make_status
from .stats import MIN_XS, is_num, pct_rank, weighted_mean
from .tdx import Bar, TdxSource, ts_code_of

Value = Optional[float]
Col = Dict[str, Value]
Log = Any  # Callable[[str], None]


# ============================================================ 统一返回结构
@dataclass
class FactorResult:
    """一个因子的取数结果。"""

    key: str                                            # fund / sector / ...
    subs: Dict[str, Col] = field(default_factory=dict)  # 子项 -> {code6: 原始值}
    sub_weights: List[float] = field(default_factory=list)
    transforms: List[str] = field(default_factory=list)  # 每个子项的 "pct" / "neg"
    status: Optional[FactorStatus] = None
    meta: Dict[str, Any] = field(default_factory=dict)

    def coverage(self) -> int:
        """子项里有效样本最多的那一列有多少只（判断这维到底算不算得出来）。"""
        best = 0
        for col in self.subs.values():
            best = max(best, sum(1 for v in col.values() if is_num(v)))
        return best

    def usable(self) -> bool:
        return bool(self.subs) and self.coverage() >= MIN_XS


# ============================================================ 小工具
def ro(path: Path) -> sqlite3.Connection:
    """只读连接（打分引擎绝不写源库）。"""
    return sqlite3.connect("file:%s?mode=ro" % str(path).replace("\\", "/"), uri=True)


def _d8(asof: str) -> str:
    return asof.replace("-", "")


def _norm_date(raw: Any) -> str:
    """源库日期可能是 20261120 或 2026-11-20，统一成带横线（产物 asof 用这个形状）。"""
    s = str(raw)
    return s if "-" in s else ("%s-%s-%s" % (s[:4], s[4:6], s[6:8]) if len(s) >= 8 else s)


# ============================================================ 股票池
def load_universe(data_dir: Path, tdx: Optional[TdxSource], limit: int = 0,
                  log: Log = print) -> Tuple[List[Dict[str, str]], Dict[str, Any]]:
    """全 A 股票池：优先 ths_board.db 的二级行业成分；没有就问 eltdx 要代码表。

    ths_board.db 的来源见 `tools/data_sources/build_boards.py`（不需要任何 Key）。
    拿不到行业归属时 `sector_code` 留空——板块因子随之判缺，不硬凑。
    """
    rows: List[Tuple[str, str, str]] = []
    db = data_dir / "ths_board.db"
    source = ""
    if db.is_file():
        try:
            con = ro(db)
            try:
                rows = con.execute(
                    "SELECT m.stock, b.code, b.name FROM board_member m "
                    "JOIN board b ON b.code = m.board_code WHERE b.sw_level = 2 "
                    "ORDER BY m.stock").fetchall()
            finally:
                con.close()
            source = "ths_board.db::board+board_member（sw_level=2）"
        except sqlite3.Error as exc:
            log("ths_board.db 读取失败（%s），改问 eltdx 要股票池" % exc)
            rows = []

    universe: List[Dict[str, str]] = []
    if rows:
        seen = set()
        for code6, scode, sname in rows:
            c = str(code6).zfill(6)
            if c in seen:
                continue
            seen.add(c)
            universe.append({"code6": c, "ts_code": ts_code_of(c),
                             "sector_code": str(scode or ""), "sector_name": str(sname or ""),
                             "name": ""})
    elif tdx is not None and tdx.available:
        for item in tdx.universe():
            universe.append({"code6": item["code6"], "ts_code": item["ts_code"],
                             "sector_code": "", "sector_name": "", "name": item["name"]})
        source = "eltdx:latest_stock_list（无行业归属 → 板块因子缺）"
    else:
        log("没有股票池源：ths_board.db 缺失且 eltdx 不可用")

    names = _name_map(data_dir)
    for row in universe:
        if not row["name"]:
            row["name"] = names.get(row["code6"], "")

    if limit:
        universe = universe[:limit]
    meta = {"source": source, "n": len(universe),
            "n_sectors": len({r["sector_code"] for r in universe if r["sector_code"]})}
    return universe, meta


def _name_map(data_dir: Path) -> Dict[str, str]:
    """名称兜底表（`data/stock_names.json`，与生产版同一份文件形状）。"""
    path = data_dir / "stock_names.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    names = raw.get("names") if isinstance(raw, dict) else None
    if not isinstance(names, dict):
        return {}
    return {str(k): str(v) for k, v in names.items() if v}


# ============================================================ 1 资金
def fund_factor(data_dir: Path, asof: str, codes: Sequence[str], windows: Sequence[int],
                window_weights: Sequence[float], tdx: Optional[TdxSource],
                reuse: Optional[Dict[str, List[Bar]]] = None, log: Log = print) -> FactorResult:
    """资金维度：AMV 占全市场比重的变化量；没有 AMV 库就用成交额份额替代。

    `window_weights` 与 `windows` 一一对应（1/3/5/10/20 日各自权重），必须是配置里那份，
    不在本函数里写死——窗口权重是口径，不是实现细节。
    """
    ww = [float(x) for x in window_weights]
    db = data_dir / "amv_board.db"
    if db.is_file():
        try:
            subs, meta = _amv_windows(db, asof, codes, windows)
            res = FactorResult("fund", subs, ww, ["pct"] * len(windows),
                               make_status("fund", MODE_PRIMARY, "amv_share",
                                           "amv_board.db::stock_amv+daily_total（%s）"
                                           % meta.get("date")), meta)
            if res.usable():
                return res
            log("AMV 库样本不足（%d 只 < %d），改走成交额份额替代" % (res.coverage(), MIN_XS))
        except sqlite3.Error as exc:
            log("AMV 库读取失败（%s），改走成交额份额替代" % exc)

    reason = "amv_board.db 缺失或样本不足"
    bars = reuse if reuse and any(b.amount > 0 for rows in reuse.values() for b in rows[:1]) else None
    if bars is None:
        if tdx is None or not tdx.available:
            return FactorResult("fund", {}, ww, ["pct"] * len(windows),
                                make_status("fund", MODE_MISSING, "无",
                                            reason="amv_board.db 缺且 eltdx 不可用"), {})
        t0 = time.time()
        bars = tdx.panel(list(codes))
        log("eltdx 成交额份额：取回 %d 只，%.1fs" % (len(bars), time.time() - t0))

    subs, meta = _turnover_windows(bars, windows, codes, asof)
    res = FactorResult("fund", subs, ww, ["pct"] * len(windows),
                       make_status("fund", MODE_SUBSTITUTE, "turnover_share",
                                   "eltdx 个股日线成交额（%s，%d 只）"
                                   % (meta.get("date"), len(bars)), reason=reason), meta)
    return res


def _amv_windows(db: Path, asof: str, codes: Sequence[str], windows: Sequence[int]
                 ) -> Tuple[Dict[str, Col], Dict[str, Any]]:
    """AMV 占比变化：`a1/total1 − a0/total0`（与生产版 fund_subs 逐式一致）。

    日期形状两种都吃（源库可能存 `2026-11-20` 或 `20261120`）：先把 distinct date 全读出来
    归一化比对，再按**原始字符串**回查明细行——比对与回查不混用两种形状。
    """
    need = max(windows) + 1
    con = ro(db)
    try:
        raw_dates = [r[0] for r in con.execute(
            "SELECT DISTINCT date FROM stock_amv ORDER BY date DESC")]
        picked = [d for d in raw_dates if _norm_date(d) <= asof][:need]
        total = {_norm_date(d): float(v) for d, v in
                 con.execute("SELECT date, total FROM daily_total") if v is not None}
        amv: Dict[str, Dict[str, float]] = {}
        if picked:
            for d, s, v in con.execute(
                    "SELECT date, stock, amv FROM stock_amv WHERE date >= ?", (picked[-1],)):
                if v is None:
                    continue
                amv.setdefault(_norm_date(d), {})[str(s).zfill(6)] = float(v)
    finally:
        con.close()

    dates = [_norm_date(d) for d in picked]
    out: Dict[str, Col] = {}
    for w in windows:
        vals: Col = {c: None for c in codes}
        if w < len(dates):
            d0, dw = dates[0], dates[w]
            t0, tw = total.get(d0), total.get(dw)
            cur, base = amv.get(d0, {}), amv.get(dw, {})
            if t0 and tw:
                for c in codes:
                    a1, a0 = cur.get(c), base.get(c)
                    if a1 is not None and a0 is not None:
                        vals[c] = a1 / t0 - a0 / tw
        out["fund_w%d" % w] = vals
    return out, {"date": dates[0] if dates else None, "dates": dates[:need]}


def _turnover_windows(bars: Dict[str, List[Bar]], windows: Sequence[int],
                      codes: Sequence[str], asof: str
                      ) -> Tuple[Dict[str, Col], Dict[str, Any]]:
    """成交额份额替代口径：`share1 − share0`，share = 个股成交额 / 当日样本内总成交额。

    与 AMV 的差别只说一句：**分子是成交额不是资金**，所以它衡量「钱过手的比重」，
    不区分主动买卖与大单结构。窗口与权重完全沿用 AMV 那套，可比性仅限横截面排序。
    """
    asof8 = _d8(asof)
    by_code: Dict[str, Dict[str, float]] = {}
    for code in codes:
        rows = bars.get(code) or []
        m = {b.date8: b.amount for b in rows if b.date8 <= asof8 and is_num(b.amount) and b.amount > 0}
        if m:
            by_code[code] = m

    all_dates = sorted({d for m in by_code.values() for d in m}, reverse=True)
    if not all_dates:
        return {}, {"date": None, "dates": []}
    keep = all_dates[: max(windows) + 1]
    totals = {d: sum(m[d] for m in by_code.values() if d in m) for d in keep}

    out: Dict[str, Col] = {}
    for w in windows:
        vals: Col = {c: None for c in codes}
        if w < len(keep):
            d0, dw = keep[0], keep[w]
            t0, tw = totals.get(d0), totals.get(dw)
            if t0 and tw:
                for c in codes:
                    m = by_code.get(c)
                    if not m or d0 not in m or dw not in m:
                        continue
                    vals[c] = m[d0] / t0 - m[dw] / tw
        out["fund_w%d" % w] = vals
    return out, {"date": keep[0], "dates": keep[: max(windows) + 1],
                 "n_with_amount": len(by_code)}


# ============================================================ 2 板块
def sector_factor(data_dir: Path, asof: str, codes: Sequence[str],
                  sector_of: Dict[str, str], price_bars: Optional[Dict[str, List[Bar]]],
                  log: Log = print) -> FactorResult:
    """板块维度：默认读板块温度；没有温度文件就退「板块指数当日涨跌幅」或成分等权涨幅。"""
    temp = _sector_temp(data_dir)
    if temp:
        temps, meta = temp
        col: Col = {c: temps.get(sector_of.get(c, ""), None) for c in codes}
        # 板块温度本身就是 0-100 的层内百分位，**不能再百分位一次**（transform="raw"）
        res = FactorResult("sector", {"sector_temp": col}, [1.0], ["raw"],
                           make_status("sector", MODE_PRIMARY, "sector_temp",
                                       "panel/sector_temp_latest.json（%s）" % meta.get("date")),
                           meta)
        if res.usable():
            return res
        log("板块温度覆盖不足（%d 只 < %d），改走板块涨幅替代" % (res.coverage(), MIN_XS))

    pct, meta = _sector_pct(data_dir, asof, sector_of, price_bars)
    if pct:
        col = {c: pct.get(sector_of.get(c, ""), None) for c in codes}
        res = FactorResult("sector", {"sector_pct": col}, [1.0], ["pct"],
                           make_status("sector", MODE_SUBSTITUTE, meta["use"], meta["detail"],
                                       reason=meta["reason"]), meta)
        if res.usable():
            return res
        log("板块涨幅覆盖不足（%d 只）" % res.coverage())

    return FactorResult("sector", {}, [1.0], ["pct"],
                        make_status("sector", MODE_MISSING, "无",
                                    reason="无板块温度文件、无板块指数、且无行业成分"), {})


def _sector_temp(data_dir: Path) -> Optional[Tuple[Dict[str, float], Dict[str, Any]]]:
    """板块温度（0-100）：钱（amv_pct）/ 价（pct）/ 权重变化 三项，层内百分位后等权。

    与生产版 sector_temp_map() 同一算法：只在 level=L2 这一层内排名（90 个板块足够做百分位）。
    L3 的中间结果个股用不到，这里直接不算。
    """
    path = data_dir / "panel" / "sector_temp_latest.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    boards = [b for b in (payload.get("boards") or []) if b.get("level") == "L2"]
    if len(boards) < MIN_XS:
        return None
    ranks = {key: pct_rank([b.get(key) for b in boards])
             for key in ("amv_pct", "pct", "weight_delta")}
    temps: Dict[str, float] = {}
    for i, b in enumerate(boards):
        v = weighted_mean([ranks["amv_pct"][i], ranks["pct"][i], ranks["weight_delta"][i]],
                          [1.0, 1.0, 1.0])
        if v is not None and b.get("code"):
            temps[str(b["code"])] = float(v)
    meta = {"date": payload.get("date"), "generated_at": payload.get("generated_at"),
            "n_boards": len(payload.get("boards") or []), "n_l2": len(boards),
            "n_temp": len(temps)}
    return temps, meta


def _sector_pct(data_dir: Path, asof: str, sector_of: Dict[str, str],
                price_bars: Optional[Dict[str, List[Bar]]]
                ) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """板块涨幅替代：① ths_index.db 的板块指数 ② 成分股等权涨幅（用同一份价格面板）。"""
    wanted = {s for s in sector_of.values() if s}
    db = data_dir / "ths_index.db"
    if db.is_file() and wanted:
        try:
            con = ro(db)
            try:
                raw_dates = [str(r[0]) for r in con.execute(
                    "SELECT DISTINCT date FROM index_daily ORDER BY date")]
                upto = [d for d in raw_dates if _norm_date(d) <= asof]
                d0 = upto[-1] if upto else None
                prev = upto[-2] if len(upto) >= 2 else None
                rows = con.execute("SELECT code, date, c FROM index_daily WHERE date IN (?, ?)",
                                   (d0, prev)).fetchall() if d0 and prev else []
            finally:
                con.close()
            closes: Dict[str, Dict[str, float]] = {}
            for code, date, c in rows:
                if c:
                    closes.setdefault(str(code), {})[str(date)] = float(c)
            pct: Dict[str, float] = {}
            for code, pair in closes.items():
                if d0 in pair and prev in pair and pair[prev] > 0:
                    pct[code] = (pair[d0] / pair[prev] - 1.0) * 100.0
            hit = {s: pct[s] for s in wanted if s in pct}
            if len(hit) >= MIN_XS:
                return hit, {"use": "board_pct", "date": _norm_date(d0),
                             "detail": "ths_index.db::index_daily 板块指数涨跌幅（%s）"
                                       % _norm_date(d0),
                             "reason": "板块温度文件缺失", "n_boards": len(hit)}
        except sqlite3.Error:
            pass

    if price_bars and sector_of:
        agg: Dict[str, List[float]] = {}
        for code, bars in price_bars.items():
            sec = sector_of.get(code)
            if not sec or len(bars) < 2:
                continue
            c1, c0 = bars[-1].close, bars[-2].close
            if c0 > 0:
                agg.setdefault(sec, []).append((c1 / c0 - 1.0) * 100.0)
        pct = {k: sum(v) / len(v) for k, v in agg.items() if v}
        if pct:
            return pct, {"use": "member_pct", "date": None,
                         "detail": "成分股等权涨幅（%d 个板块 / %d 只成分）"
                                   % (len(pct), sum(len(v) for v in agg.values())),
                         "reason": "板块温度与板块指数均不可用", "n_boards": len(pct)}
    return {}, {"use": "none", "detail": "", "reason": ""}


# ============================================================ 3 趋势 / 量价
def price_factor(data_dir: Path, asof: str, universe: Sequence[Dict[str, str]],
                 tdx: Optional[TdxSource], index_src: str = "auto", log: Log = print
                 ) -> Tuple[FactorResult, FactorResult, Dict[str, Any],
                            Optional[Dict[str, List[Bar]]]]:
    """趋势 + 量价：优先 track_pool 的日线面板；没有就走 eltdx 日线。

    返回 (趋势, 量价, 台账 meta, 价格面板)。面板顺手给板块因子做「成分等权涨幅」兜底。
    """
    codes = [u["code6"] for u in universe]
    use_primary = False
    reason = ""
    meta: Dict[str, Any] = {}
    panel: Optional[Dict[str, List[Bar]]] = None
    floats: Dict[str, float] = {}

    db = data_dir / "track_pool.db"
    if db.is_file():
        try:
            panel, floats, meta = _track_pool_panel(db, codes, asof, log)
            use_primary = bool(panel)
            reason = "" if panel else "track_pool.db 面板为空（无 K 线或复权因子）"
        except sqlite3.Error as exc:
            reason = "track_pool.db 读取失败（%s）" % exc
            log(reason)

    if not panel and tdx is not None and tdx.available:
        log("趋势/量价改走 eltdx 个股日线 …")
        t0 = time.time()
        panel, floats, meta = _tdx_panel(tdx, codes, asof, log)
        meta["elapsed_s"] = round(time.time() - t0, 1)
        reason = reason or "track_pool.db 缺失"
        use_primary = False

    if not panel:
        status = make_status("trend", MODE_MISSING, "无",
                             reason=reason or "track_pool.db 与 eltdx 均不可用")
        return (FactorResult("trend", {}, [], [], status, {}),
                FactorResult("volprice", {}, [], [], status, {}), meta, None)

    idx_close, idx_used = _index_close(data_dir, asof, tdx, index_src, log)
    trend, volp, stats = _compute_price_subs(panel, floats, idx_close, meta.get("calendar") or [])
    mode = MODE_PRIMARY if use_primary else MODE_SUBSTITUTE
    usage = "track_pool_kline" if use_primary else "eltdx_daily"
    detail = "%s（K 线至 %s；沪深300 源 %s）" % (
        "track_pool.db::kline+factor+float_shares_events" if use_primary
        else "eltdx 个股日线（前复权）", meta.get("last_date"), idx_used or "缺")
    trend_res = FactorResult("trend", trend, [1.0, 1.0], ["pct", "pct"],
                             make_status("trend", mode, usage, detail, reason=reason), dict(meta))
    volp_res = FactorResult("volprice", volp, [1.0, 1.0], ["neg", "pct"],
                            make_status("volprice", mode, usage, detail, reason=reason), dict(meta))
    meta = dict(meta, index_src=idx_used, subs=stats,
                float_note=meta.get("float_note", ""))
    trend_res.meta.update({"index_src": idx_used, "subs": stats})
    volp_res.meta.update({"index_src": idx_used, "subs": stats})
    return trend_res, volp_res, meta, panel


def _price_decimals(code6: str) -> int:
    """前复权价格精度：场内基金 3 位、其余 2 位（与生产链 track_local_rebuild 一致）。"""
    return 3 if (code6[:1] == "5" or code6[:2] in ("15", "16", "18")) else 2


def _calendar(con: sqlite3.Connection) -> List[str]:
    """近 90 个交易日（升序）。先认生产惯例的 000001.SZ，没有就拿数据最新的那只票当锚。

    为什么要兜底：别人的 kline 表不一定收 000001.SZ（自建库常见），拿不到日历就会把
    趋势/量价整维误判成缺 —— 那是把「我找不到参考系」说成「市场没有数据」。
    """
    cal = sorted(str(r[0]) for r in con.execute(
        "SELECT DISTINCT trade_date FROM kline WHERE ts_code='000001.SZ' "
        "ORDER BY trade_date DESC LIMIT 90"))
    if cal:
        return cal
    ref = con.execute("SELECT ts_code FROM kline GROUP BY ts_code "
                      "ORDER BY MAX(trade_date) DESC LIMIT 1").fetchone()
    if not ref:
        return []
    return sorted(str(r[0]) for r in con.execute(
        "SELECT DISTINCT trade_date FROM kline WHERE ts_code=? "
        "ORDER BY trade_date DESC LIMIT 90", (ref[0],)))


def _track_pool_panel(db: Path, codes: Sequence[str], asof: str, log: Log
                      ) -> Tuple[Dict[str, List[Bar]], Dict[str, float], Dict[str, Any]]:
    """从 track_pool.db 直接拼面板：前复权收盘 + 逐日 PIT 流通股本。

    与 `track_data.get_panel()` 同口径，但不搬那 853 行：这里只做打分要的三件事——
    取窗口内 K 线、乘复权因子、as-of 对齐流通股本。**双价口径**照旧：
    收益率/均线用前复权价；换手率用「成交量 ÷ 当日 PIT 流通股本」。
    """
    ts_to_code = {ts_code_of(c): c for c in codes}
    end8 = _d8(asof)
    con = ro(db)
    try:
        cal = _calendar(con)
        if not cal:
            raise sqlite3.Error("kline 无交易日历")
        start = cal[0]
        dashed = "-" in cal[0]          # 源库日期形状可能是 20261120 或 2026-11-20，跟着源走
        end = asof if dashed else end8
        rows = con.execute(
            "SELECT k.ts_code, k.trade_date, k.close, k.vol, f.qfq_scale, f.qfq_offset "
            "FROM kline k JOIN factor f ON k.ts_code=f.ts_code AND k.trade_date=f.trade_date "
            "WHERE k.trade_date >= ? AND k.trade_date <= ? ORDER BY k.ts_code, k.trade_date",
            (start, min(end, cal[-1]))).fetchall()
        events: Dict[str, Tuple[List[int], List[float]]] = {}
        for ts, eff, fs in con.execute(
                "SELECT ts_code, eff_date, float_shares FROM float_shares_events "
                "WHERE float_shares IS NOT NULL AND float_shares > 0 "
                "ORDER BY ts_code, eff_date"):
            ek, ev = events.setdefault(str(ts), ([], []))
            ek.append(int(eff))
            ev.append(float(fs))
        anchor = {str(t): float(v) for t, v in
                  con.execute("SELECT ts_code, float_shares FROM float_anchor "
                              "WHERE float_shares > 0")}
    finally:
        con.close()

    panel: Dict[str, List[Bar]] = {}
    last_fs: Dict[str, float] = {}
    for ts, d, close_raw, vol, sc, of in rows:
        code = ts_to_code.get(str(ts))
        if code is None or close_raw is None or sc is None or of is None:
            continue      # 复权因子缺失 → 这根不上（与 get_panel 丢弃语义一致）
        close = round(float(close_raw) * float(sc) + float(of), _price_decimals(code))
        if close <= 0:
            continue
        fs = _pit_float(events.get(str(ts)), anchor.get(str(ts)), str(d))
        panel.setdefault(code, []).append(Bar(str(d), close, float(vol or 0.0), 0.0, fs))
        last_fs[code] = fs

    for bars in panel.values():
        bars.sort(key=lambda b: b.date8)
    last_date = max((b[-1].date8 for b in panel.values() if b), default=None)
    meta = {"source": "track_pool.db::kline+factor+float_shares_events", "calendar": cal,
            "last_date": last_date, "n_codes": len(panel),
            "float_note": "PIT 流通股本（as-of 对齐）"}
    log("track_pool 面板 %d 只 / K 线至 %s" % (len(panel), last_date))
    return panel, last_fs, meta


def _pit_float(events: Optional[Tuple[List[int], List[float]]], anchor: Optional[float],
               date8: str) -> float:
    """点-in-time 流通股本：eff_date ≤ 当日 的最近一条；无事件回落锚点；都没有 → 0（缺）。"""
    if events:
        keys, vals = events
        pos = bisect.bisect_right(keys, int(date8)) - 1
        if pos >= 0:
            return float(vals[pos])
        return 0.0          # 事件全晚于当日：不拿未来股本，判缺
    return float(anchor) if anchor else 0.0


def _tdx_panel(tdx: TdxSource, codes: Sequence[str], asof: str, log: Log
               ) -> Tuple[Dict[str, List[Bar]], Dict[str, float], Dict[str, Any]]:
    """eltdx 面板：前复权日线 + 当前流通股本快照（非 PIT，偏差写进 docs/SCORE.md）。"""
    bars = tdx.panel(list(codes))
    profiles = tdx.profiles(list(codes))
    asof8 = _d8(asof)
    panel: Dict[str, List[Bar]] = {}
    floats: Dict[str, float] = {}
    for code, rows in bars.items():
        keep = [b for b in rows if b.date8 <= asof8]
        if len(keep) < 2:
            continue
        fs = float(profiles.get(code) or 0.0)
        floats[code] = fs
        panel[code] = [Bar(b.date8, b.close, b.vol_lots, b.amount, fs) for b in keep]
    calendar = sorted({b.date8 for rows in panel.values() for b in rows})
    last_date = calendar[-1] if calendar else None
    meta = {"source": "eltdx:bars.get(adjust=qfq)", "calendar": calendar,
            "last_date": last_date, "n_codes": len(panel),
            "float_note": "流通股本用当前快照（eltdx 无历史股本序列），换手率历史值有偏"}
    log("eltdx 面板 %d 只 / K 线至 %s" % (len(panel), last_date))
    return panel, floats, meta


def _index_close(data_dir: Path, asof: str, tdx: Optional[TdxSource], index_src: str,
                 log: Log) -> Tuple[Dict[str, float], str]:
    """沪深300 收盘序列（20 日相对超额基准）。

    优先级：ths_index.db（真实指数日线）→ track_pool.kline 的 000300.SH → eltdx sh000300。
    `--index-src kline` 可强制只走 track_pool（与生产版对表用）。
    """
    order = {"auto": ("ths", "kline", "eltdx"), "ths": ("ths",), "kline": ("kline",),
             "eltdx": ("eltdx",)}.get(index_src, ("ths", "kline", "eltdx"))
    for src in order:
        if src == "ths":
            db = data_dir / "ths_index.db"
            if not db.is_file():
                continue
            try:
                con = ro(db)
                try:
                    rows = con.execute(
                        "SELECT date, c FROM index_daily WHERE code='000300.SH' "
                        "ORDER BY date DESC LIMIT 60").fetchall()
                finally:
                    con.close()
            except sqlite3.Error:
                continue
            out = {_d8(_norm_date(d)): float(c) for d, c in rows if c}
            if out:
                return out, "ths_index.db::index_daily(000300.SH)"
        elif src == "kline":
            db = data_dir / "track_pool.db"
            if not db.is_file():
                continue
            try:
                con = ro(db)
                try:
                    rows = con.execute(
                        "SELECT trade_date, close FROM kline WHERE ts_code='000300.SH' "
                        "ORDER BY trade_date DESC LIMIT 60").fetchall()
                finally:
                    con.close()
            except sqlite3.Error:
                continue
            out = {_d8(_norm_date(d)): float(c) for d, c in rows if c}
            if out:
                return out, "track_pool.db::kline(000300.SH)"
        elif src == "eltdx":
            if tdx is None or not tdx.available:
                continue
            out, label = tdx.index_close()
            if out:
                return out, label
    log("沪深300 序列全部不可用 → 趋势维只剩均线排列（相对超额缺项）")
    return {}, ""


def _compute_price_subs(panel: Dict[str, List[Bar]], floats: Dict[str, float],
                        idx_close: Dict[str, float], calendar: Sequence[str]
                        ) -> Tuple[Dict[str, Col], Dict[str, Col], Dict[str, Any]]:
    """按票算趋势/量价四个子项（与生产版 price_subs 同一套判据）。"""
    codes = list(panel.keys())
    ma: Col = {c: None for c in codes}
    excess: Col = {c: None for c in codes}
    turnover: Col = {c: None for c in codes}
    volratio: Col = {c: None for c in codes}

    cal = list(calendar)
    stale_cut = cal[-5] if len(cal) >= 5 else (cal[0] if cal else "")
    n_short = 0
    for code, bars in panel.items():
        if len(bars) < 60 or (stale_cut and bars[-1].date8 < stale_cut):
            n_short += 1
            continue
        closes = [b.close for b in bars]
        ma5 = sum(closes[-5:]) / 5.0
        ma20 = sum(closes[-20:]) / 20.0
        ma60 = sum(closes[-60:]) / 60.0
        ma[code] = 50.0 * (ma5 > ma20) + 50.0 * (ma20 > ma60)

        c1, c0 = closes[-1], closes[-21]
        i1, i0 = idx_close.get(bars[-1].date8), idx_close.get(bars[-21].date8)
        if c0 > 0 and i1 and i0 and i0 > 0:
            excess[code] = (c1 / c0 - 1.0 - (i1 / i0 - 1.0)) * 100.0

        turns = []
        for b in bars[-20:]:
            fs = b.float_shares or floats.get(code, 0.0)
            if fs and fs > 0:
                turns.append(b.vol_lots / fs * 100.0)
        if len(turns) >= 10:
            turnover[code] = sum(turns) / len(turns)

        v5 = sum(b.vol_lots for b in bars[-5:]) / 5.0
        v60 = sum(b.vol_lots for b in bars[-60:]) / 60.0
        if v60 > 0:
            volratio[code] = v5 / v60

    stats = {"n_codes": len(codes), "n_scored": len(codes) - n_short,
             "n_insufficient": n_short, "stale_cut": stale_cut,
             "n_excess": sum(1 for v in excess.values() if is_num(v)),
             "n_turnover": sum(1 for v in turnover.values() if is_num(v))}
    return ({"trend_ma": ma, "trend_excess": excess},
            {"vp_turnover": turnover, "vp_volratio": volratio}, stats)


# ============================================================ 4 估值
def valuation_factor(out_dir: Path, asof: str, codes: Sequence[str], offline: bool,
                     log: Log = print) -> FactorResult:
    """估值维度：PE-TTM / PB 当日横截面快照（本地无全 A 估值历史，快照是设计不是缺陷）。

    取数顺序：`<out>/cache/valuation_<YYYYMMDD>.json` → 腾讯批量行情。缓存按日一份，
    同一天重跑不重复打网络；跨日不混用（旧快照当新快照 = 编造）。
    """
    d8 = _d8(asof)
    cache = out_dir / "cache" / ("valuation_%s.json" % d8)
    raw: Dict[str, List[Any]] = {}
    if cache.is_file():
        try:
            loaded = json.loads(cache.read_text(encoding="utf-8")) or {}
            raw = {str(k): v for k, v in loaded.items()} if isinstance(loaded, dict) else {}
        except (OSError, ValueError):
            raw = {}
    used_cache = bool(raw)
    if len(raw) < len(codes) * 0.8 and not offline:
        log("估值快照拉取腾讯批量行情（%d 只）…" % len(codes))
        t0 = time.time()
        fetched = _tencent_batch(codes)
        log("腾讯批量 %d 只 / %.1fs" % (len(fetched), time.time() - t0))
        if fetched:
            raw, used_cache = fetched, False
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    pe: Col = {c: None for c in codes}
    pb: Col = {c: None for c in codes}
    names: Dict[str, str] = {}
    for c in codes:
        v = raw.get(c)
        if not v or len(v) < 3:
            continue
        if v[0]:
            names[c] = str(v[0])
        if is_num(v[1]) and float(v[1]) > 0:      # 亏损 PE≤0 → 缺项
            pe[c] = float(v[1])
        if is_num(v[2]) and float(v[2]) > 0:      # 净资产为负 → 缺项
            pb[c] = float(v[2])

    if not raw:
        return FactorResult("value", {}, [1.0, 1.0], ["neg", "neg"],
                            make_status("value", MODE_MISSING, "无",
                                        reason="估值快照缓存与腾讯行情均不可用"), {"n_raw": 0})
    detail = ("估值快照缓存（%s）" % d8) if used_cache else "腾讯批量行情 qt.gtimg.cn（当日快照）"
    res = FactorResult("value", {"val_pe": pe, "val_pb": pb}, [1.0, 1.0], ["neg", "neg"],
                       make_status("value", MODE_PRIMARY,
                                   "valuation_cache" if used_cache else "valuation_snapshot",
                                   detail), {"n_raw": len(raw)})
    res.meta["names"] = names
    return res


def _tencent_batch(codes: Sequence[str], timeout: float = 8.0) -> Dict[str, List[Any]]:
    """腾讯批量行情（与生产版同一接口、同一字段位）：返回 {code6: [name, pe, pb]}。"""
    out: Dict[str, List[Any]] = {}
    for i in range(0, len(codes), 60):
        chunk = codes[i:i + 60]
        q = ",".join(("sh" if c[0] == "6" else "sz" if c[0] in "03" else "bj") + c
                     for c in chunk)
        url = "http://qt.gtimg.cn/q=" + q
        text = ""
        for attempt in (1, 2):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    text = resp.read().decode("gbk", "ignore")
                break
            except Exception:  # noqa: BLE001 - 网络抖动重试一次，仍失败就整体降级
                if attempt == 2:
                    text = ""
                time.sleep(0.4)
        for line in text.split("\n"):
            if "=" not in line:
                continue
            body = line.split("=", 1)[1].strip().strip(";").strip('"')
            f = body.split("~")
            if len(f) < 47:
                continue
            try:
                pe = float(f[39]) if f[39] not in ("", "-") else None
            except ValueError:
                pe = None
            try:
                pb = float(f[46]) if f[46] not in ("", "-") else None
            except ValueError:
                pb = None
            out[str(f[2])] = [f[1], pe, pb]
        time.sleep(0.05)
    return out


# ============================================================ 5 质量
def quality_factor(data_dir: Path, asof: str, codes: Sequence[str]) -> FactorResult:
    """质量维度：ROE / 净利同比（PIT：公告日 ≤ asof 的最新报告期）。

    `track_pool.db::fundamental` 是唯一源。没有这张表就整维跳过——ROE 不是能从日线里
    推出来的东西，硬算一个「近似 ROE」就是编造。
    """
    db = data_dir / "track_pool.db"
    if not db.is_file():
        return FactorResult("quality", {}, [1.0, 1.0], ["pct", "pct"],
                            make_status("quality", MODE_MISSING, "无",
                                        reason="track_pool.db 缺失（无 fundamental 表）"), {})
    d8 = _d8(asof)
    try:
        con = ro(db)
        try:
            rows = con.execute(
                "SELECT f.ts_code, f.report_date, f.roe, f.net_growth FROM fundamental f "
                "WHERE REPLACE(f.announce_time,'-','') <= ? AND f.report_date = ("
                "  SELECT MAX(g.report_date) FROM fundamental g "
                "  WHERE g.ts_code = f.ts_code AND REPLACE(g.announce_time,'-','') <= ?)",
                (d8, d8)).fetchall()
        finally:
            con.close()
    except sqlite3.Error as exc:
        return FactorResult("quality", {}, [1.0, 1.0], ["pct", "pct"],
                            make_status("quality", MODE_MISSING, "无",
                                        reason="fundamental 表不可读（%s）" % exc), {})

    roe: Col = {c: None for c in codes}
    growth: Col = {c: None for c in codes}
    reports: Dict[str, int] = {}
    known = set(codes)
    for ts, report_date, roe_v, growth_v in rows:
        code = str(ts).split(".")[0].zfill(6)
        if code not in known:
            continue
        if is_num(roe_v):
            roe[code] = float(roe_v)
        if is_num(growth_v):
            growth[code] = float(growth_v)
        if report_date:
            reports[str(report_date)] = reports.get(str(report_date), 0) + 1
    latest = max(reports.items(), key=lambda kv: kv[1])[0] if reports else None
    n = sum(1 for v in roe.values() if is_num(v))
    return FactorResult("quality", {"q_roe": roe, "q_growth": growth}, [1.0, 1.0], ["pct", "pct"],
                        make_status("quality", MODE_PRIMARY, "fundamental",
                                    "track_pool.db::fundamental（PIT，最新报告期 %s，%d 只）"
                                    % (latest, n)),
                        {"latest_report": latest, "n": n})
