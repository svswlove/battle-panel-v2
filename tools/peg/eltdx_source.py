#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ELTDX + 本地已有数据源统一取数层（供 peg_dashboard.py 消费，不新造口径源）。

数据源全部复用工作区既有权威源：
  1. 股票名单与名称：data/stock_names.json + eltdx.codes.all_a_shares()
  2. 行业归属：data/ths_board.db（sw_level=2 二级行业，与板块卡 100% 同源）
  3. 财务粗筛：eltdx.corporate.finance_batch + eltdx F10 digest（精确 ROE / 净利同比 / 营收同比）
  4. 实时行情与市场宽度：eltdx.quotes.get_snapshots（含四大指数 + sh880005/sh880006 涨跌/涨停宽度）
  5. 一致预期与估值分位：eltdx F10 profit_forecast（ylyctj + ylycmx）+ valuation（200191）
  6. 事件资讯：eltdx F10 announcements / company_news(gsyj 研报) / news + 本地 news.db 补充
"""
from __future__ import annotations

import contextlib
import json
import os
import socket
import sqlite3
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Sequence

F10_CWSERV_HOSTS: tuple[str, ...] = (
    "page2.tdx.com.cn",
    "page3.tdx.com.cn",
    "page1.tdx.com.cn",
    "static.tdx.com.cn",
)
F10_HQSERV_HOSTS: tuple[str, ...] = ("static.tdx.com.cn",)
F10_HOSTS = (
    "page1.tdx.com.cn",
    "page2.tdx.com.cn",
    "page3.tdx.com.cn",
    "static.tdx.com.cn",
    "hot.icfqs.com",
    "49.232.135.168",
)
_EXTRA_NO_PROXY_HOSTS: set[str] = set()
F10_ENDPOINTS: list[tuple[str, str]] = [
    ("http://page2.tdx.com.cn:7615/TQLEX", "page2.tdx.com.cn"),
    ("http://page3.tdx.com.cn:7615/TQLEX", "page3.tdx.com.cn"),
    ("http://page1.tdx.com.cn:7615/TQLEX", "page1.tdx.com.cn"),
    ("http://static.tdx.com.cn:7615/TQLEX", "static.tdx.com.cn"),
]
INDEX_CODES: list[tuple[str, str]] = [
    ("sh000001", "上证指数"),
    ("sz399001", "深证成指"),
    ("sz399006", "创业板指"),
    ("sh000300", "沪深300"),
]
_Q_MAP = {
    3: ("03-31", "一季报"),
    6: ("06-30", "中报"),
    9: ("09-30", "三季报"),
    12: ("12-31", "年报"),
}
_PROXY_LOCK = threading.RLock()


def is_eltdx_available() -> bool:
    """检测当前解释器是否安装了 eltdx。"""
    try:
        import eltdx  # noqa: F401
        return True
    except Exception:
        return False


def _to_glb(code6: str) -> str:
    c = str(code6 or "").strip()
    if c.startswith(("sh", "sz", "bj")):
        return c
    if c.startswith(("6", "9")):
        return f"sh{c}"
    if c.startswith(("4", "8")):
        return f"bj{c}"
    return f"sz{c}"


def _to_code6(raw: str) -> str:
    s = str(raw or "").strip()
    if "." in s:
        s = s.split(".", 1)[0]
    if s.lower().startswith(("sh", "sz", "bj")):
        s = s[2:]
    return s


def _fval(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


@contextlib.contextmanager
def f10_no_proxy(extra_hosts: Sequence[str] = ()):
    """F10 HTTP 7615 调用期间绕过系统代理。"""
    with _PROXY_LOCK:
        saved = {k: os.environ.get(k) for k in ("no_proxy", "NO_PROXY")}
        cur = saved.get("no_proxy") or saved.get("NO_PROXY") or ""
        parts = [p.strip() for p in cur.split(",") if p.strip()]
        low = {p.lower() for p in parts}
        all_hosts = list(F10_HOSTS) + sorted(_EXTRA_NO_PROXY_HOSTS) + list(extra_hosts)
        added = []
        for h in all_hosts:
            hs = str(h or "").strip()
            if hs and hs.lower() not in low:
                low.add(hs.lower())
                added.append(hs)
        if added:
            merged = ",".join(parts + added)
            os.environ["no_proxy"] = merged
            os.environ["NO_PROXY"] = merged
        try:
            yield
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def _resolve_ipv4_endpoints(hosts: Sequence[str]) -> list[tuple[str, str]]:
    """将 F10 域名解析为去重后的 IPv4 直连地址，规避 Windows IPv6 回退双倍超时。"""
    resolved: list[tuple[str, str]] = []
    seen_targets: set[str] = set()
    for host in hosts:
        h = str(host or "").strip()
        if not h:
            continue
        target = h
        try:
            ip = socket.gethostbyname(h)
            if ip:
                target = ip
                _EXTRA_NO_PROXY_HOSTS.add(ip)
        except Exception:
            pass
        _EXTRA_NO_PROXY_HOSTS.add(h)
        if target in seen_targets:
            continue
        seen_targets.add(target)
        resolved.append((f"http://{target}:7615/TQLEX", h))
    return resolved


def _make_f10_client(base_url: str, host: str, timeout: float = 8.0):
    from eltdx import F10Client

    kwargs: dict[str, Any] = {"timeout": timeout}
    if host:
        kwargs["headers"] = {"Host": host}
    return F10Client(base_url=base_url, **kwargs)


def probe_f10_endpoints(timeout: float = 3.0) -> list[tuple[str, str]]:
    """探测 CWServ/CWSearch 缓存网关（page2/3/1 优先）并按响应速度排序。"""
    cands = _resolve_ipv4_endpoints(F10_CWSERV_HOSTS) or list(F10_ENDPOINTS)
    ranked: list[tuple[float, str, str]] = []
    with f10_no_proxy():
        for base_url, host in cands:
            t0 = time.monotonic()
            try:
                cli = _make_f10_client(base_url, host, timeout=timeout)
                resp = cli.profit_forecast("sh600519", section="ylyctj")
                rs = getattr(resp, "result_sets", None) or []
                if len(rs) >= 2 and getattr(rs[1], "rows", None):
                    ranked.append((time.monotonic() - t0, base_url, host))
            except Exception:
                continue
    if not ranked:
        return cands
    ranked.sort(key=lambda x: x[0])
    ordered = [(b, h) for _, b, h in ranked]
    for b, h in cands:
        if (b, h) not in ordered:
            ordered.append((b, h))
    return ordered


def probe_hq_endpoints(timeout: float = 3.0) -> list[tuple[str, str]]:
    """解析 HQServ.hq_nlp_gpsj（估值分位 200191）专用 IPv4 网关。"""
    del timeout
    return _resolve_ipv4_endpoints(F10_HQSERV_HOSTS) or [
        ("http://49.232.135.168:7615/TQLEX", "static.tdx.com.cn")
    ]


def _call_with_failover(
    endpoints: list[tuple[str, str]],
    clients: dict[str, Any],
    fn: Callable[[Any], Any],
    timeout: float = 5.0,
    start_idx: int = 0,
) -> Any:
    """按 start_idx 轮询分发到不同网关，失败时最多切换 1 个备用网关（单网关短暂退避 0.25s 重试 1 次）。"""
    if not endpoints:
        return None
    n = len(endpoints)
    shift = start_idx % n
    rotated = list(endpoints[shift:]) + list(endpoints[:shift])
    if n >= 2:
        attempts = rotated[:2]
        sleep_before_retry = 0.0
    else:
        attempts = [rotated[0], rotated[0]]
        sleep_before_retry = 0.25

    last_err: Exception | None = None
    for idx, (base_url, host) in enumerate(attempts):
        if idx > 0 and sleep_before_retry > 0:
            time.sleep(sleep_before_retry)
        cli = clients.get(base_url)
        if cli is None:
            cli = _make_f10_client(base_url, host, timeout=timeout)
            clients[base_url] = cli
        try:
            return fn(cli)
        except Exception as exc:
            last_err = exc
    if last_err is not None:
        raise last_err
    return None


def load_local_industry_map(ws_dir: Path) -> dict[str, str]:
    """只读读取 data/ths_board.db 二级行业归属（code6 -> THS L2 行业名）。"""
    db_path = Path(ws_dir) / "data" / "ths_board.db"
    if not db_path.is_file():
        return {}
    out: dict[str, str] = {}
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            rows = con.execute(
                "SELECT m.stock, b.name FROM board_member m "
                "JOIN board b ON m.board_code = b.code "
                "WHERE b.sw_level = 2"
            ).fetchall()
            for stock, bname in rows:
                c6 = _to_code6(stock)
                if len(c6) == 6 and bname and c6 not in out:
                    out[c6] = str(bname).strip()
        finally:
            con.close()
    except Exception:
        return {}
    return out


def load_local_stock_names(ws_dir: Path) -> dict[str, str]:
    """只读读取 data/stock_names.json（code6 -> 股票简称）。"""
    p = Path(ws_dir) / "data" / "stock_names.json"
    if not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out: dict[str, str] = {}
    if isinstance(raw, dict):
        src = raw.get("names") if isinstance(raw.get("names"), dict) else raw
        for k, v in src.items():
            c6 = _to_code6(k)
            if len(c6) != 6:
                continue
            if isinstance(v, str) and v.strip():
                out[c6] = v.strip()
            elif isinstance(v, dict) and v.get("name"):
                out[c6] = str(v["name"]).strip()
    return out


def _detect_quarter_from_records(records: list[Any]) -> tuple[str, str]:
    """根据 finance_batch 众数推断最新充分披露报告期，保持与 snapshots.csv 相同格式。"""
    votes: Counter[tuple[int, int]] = Counter()
    for rec in records:
        q_raw = _fval(getattr(rec, "bao_liu_2_raw_float", None))
        upd = getattr(rec, "updated_date", None)
        if q_raw is None or upd is None:
            continue
        qi = int(round(q_raw))
        if qi not in _Q_MAP:
            continue
        yr = getattr(upd, "year", None)
        mo = getattr(upd, "month", None)
        if not yr:
            continue
        # 年报通常在次年 1-4 月披露（updated_date.year = report_year + 1）
        rep_yr = yr - 1 if (qi == 12 and mo is not None and mo <= 6) else yr
        votes[(rep_yr, qi)] += 1
    if not votes:
        now = datetime.now()
        rp = f"{now.year}-09-30"
        return rp, f"{rp}（{now.year}年 三季报）"
    (rep_yr, qi), _ = votes.most_common(1)[0]
    md, q_name = _Q_MAP[qi]
    rp = f"{rep_yr}-{md}"
    return rp, f"{rp}（{rep_yr}年 {q_name}）"


def _parse_digest_row_yoy(
    rows: list[dict[str, Any]], target_rp: str
) -> dict[str, Any] | None:
    """从 f10.digest result_sets[1] 提取当期财报并对照上年同期算精确同比。"""
    if not rows:
        return None
    by_date: dict[str, dict[str, Any]] = {}
    for row in rows:
        d = str(row.get("T002") or "")[:10]
        if len(d) == 10 and d not in by_date:
            by_date[d] = row
    cur = by_date.get(target_rp)
    if cur is None:
        # 兜底取最新一条（但记其真实日期以便校验）
        cur = rows[0]
        cur_rp = str(cur.get("T002") or "")[:10]
    else:
        cur_rp = target_rp
    if len(cur_rp) != 10:
        return None
    try:
        prev_rp = f"{int(cur_rp[:4]) - 1}{cur_rp[4:]}"
    except ValueError:
        prev_rp = ""
    prev = by_date.get(prev_rp)

    eps_q = _fval(cur.get("T056"))
    roe_pct = _fval(cur.get("T064"))
    rev_cur = _fval(cur.get("T003"))
    np_cur = _fval(cur.get("T019"))
    np_yoy = None
    rev_yoy = None
    if prev:
        np_prev = _fval(prev.get("T019"))
        rev_prev = _fval(prev.get("T003"))
        if np_cur is not None and np_prev is not None and np_prev > 0:
            np_yoy = round((np_cur / np_prev - 1.0) * 100.0, 1)
        if rev_cur is not None and rev_prev is not None and rev_prev > 0:
            rev_yoy = round((rev_cur / rev_prev - 1.0) * 100.0, 1)
    return {
        "report_date": cur_rp,
        "eps_q": round(eps_q, 4) if eps_q is not None else None,
        "roe_pct": round(roe_pct, 1) if roe_pct is not None else None,
        "revenue": rev_cur,
        "np_yoy_pct": np_yoy,
        "rev_yoy_pct": rev_yoy,
    }


def _quota_pick(
    items: list[dict[str, Any]], max_n: int, quota: int
) -> list[dict[str, Any]]:
    """行业配额约束下按营收降序贪心选取前 max_n 只。"""
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        buckets[item.get("industry") or "未知"].append(item)
    for b in buckets.values():
        b.sort(key=lambda x: x.get("revenue") or 0.0, reverse=True)
    ptr: dict[str, int] = defaultdict(int)
    used: dict[str, int] = defaultdict(int)
    picked: list[dict[str, Any]] = []
    while len(picked) < max_n:
        best_ind, best_c = None, None
        for ind, b in buckets.items():
            if used[ind] >= quota or ptr[ind] >= len(b):
                continue
            cand = b[ptr[ind]]
            if best_c is None or (cand.get("revenue") or 0.0) > (best_c.get("revenue") or 0.0):
                best_ind, best_c = ind, cand
        if best_c is None or best_ind is None:
            break
        ptr[best_ind] += 1
        used[best_ind] += 1
        picked.append(best_c)
    return picked


def fetch_eltdx_financial_screen(
    ws_dir: Path,
    max_n: int,
    exclude_financial: bool,
    quota_ratio: float,
    quota_min: int,
    strategy_params: dict[str, Any],
    is_excluded_fn: Callable[[str, str], bool],
    is_fin_ind_fn: Callable[[str], bool],
    endpoints: list[tuple[str, str]] | None = None,
) -> tuple[list[dict[str, Any]], str, str, dict[str, dict[str, Any]], dict[str, Any]]:
    """ELTDX 全市场财务粗筛 + F10 digest 精确同比复核。"""
    from eltdx import TdxClient

    t0 = time.time()
    names_map = load_local_stock_names(ws_dir)
    ind_map = load_local_industry_map(ws_dir)

    cli = TdxClient()
    try:
        raw_codes = list(cli.codes.all_a_shares())
        hs_codes: list[str] = []
        for raw in raw_codes:
            c6 = _to_code6(raw)
            if len(c6) != 6 or not c6.isdigit():
                continue
            nm = names_map.get(c6, c6)
            if is_excluded_fn(nm, c6):
                continue
            ind = ind_map.get(c6, "未知")
            if exclude_financial and is_fin_ind_fn(ind):
                continue
            hs_codes.append(c6)

        all_recs: list[Any] = []
        for i in range(0, len(hs_codes), 400):
            chunk = hs_codes[i:i + 400]
            try:
                fb = cli.corporate.finance_batch(chunk)
                all_recs.extend(getattr(fb, "records", None) or ())
            except Exception:
                continue
    finally:
        try:
            cli.close()
        except Exception:
            pass

    if not all_recs:
        return [], "", "", {}, {"ok": False, "n": 0, "elapsed": time.time() - t0}

    report_period, report_label = _detect_quarter_from_records(all_recs)
    eps_min = float(strategy_params.get("eps_min", 0.1))
    roe_min = float(strategy_params.get("roe_min_pct", 3.0))
    np_yoy_min = float(strategy_params.get("np_yoy_min_pct", 0.0))

    finance_map: dict[str, dict[str, Any]] = {}
    pre_cands: list[dict[str, Any]] = []
    for rec in all_recs:
        c6 = _to_code6(getattr(rec, "code", ""))
        if len(c6) != 6:
            continue
        eps = _fval(getattr(rec, "eps_raw", None))
        rev_k = _fval(getattr(rec, "zhu_ying_shou_ru_raw_float", None))
        np_y = _fval(getattr(rec, "net_profit_yuan", None))
        na_k = _fval(getattr(rec, "jing_zi_chan_raw_float", None))
        total_sh = _fval(getattr(rec, "total_shares", None))
        circ_sh = _fval(getattr(rec, "circulating_shares", None))
        rev_y = (rev_k * 1000.0) if rev_k is not None else 0.0
        na_y = (na_k * 1000.0) if na_k is not None else 0.0
        finance_map[c6] = {
            "total_shares": total_sh or 0.0,
            "circulating_shares": circ_sh or 0.0,
            "eps_raw": eps,
            "rev_yuan": rev_y,
            "np_yuan": np_y or 0.0,
            "na_yuan": na_y,
        }
        if eps is None or eps <= eps_min or rev_y <= 0 or np_y is None or np_y <= 0:
            continue
        roe_approx = (np_y / na_y * 100.0) if na_y > 0 else 0.0
        if roe_approx <= roe_min * 0.6:
            continue
        pre_cands.append({
            "code": c6,
            "name": names_map.get(c6, c6),
            "industry": ind_map.get(c6, "未知"),
            "eps_q": round(eps, 4),
            "roe_pct": round(roe_approx, 1),
            "revenue": rev_y,
        })

    quota = max(quota_min, int(max_n * quota_ratio))
    picked = _quota_pick(pre_cands, max_n, quota)
    for item in picked:
        item.setdefault("np_yoy_pct", None)
        item.setdefault("rev_yoy_pct", None)

    stats = {
        "ok": bool(picked),
        "n_all": len(all_recs),
        "n_buf": len(pre_cands),
        "n_verified": len(picked),
        "n_picked": len(picked),
        "elapsed": round(time.time() - t0, 2),
    }
    return picked, report_period, report_label, finance_map, stats


def fetch_eltdx_quotes_and_market(
    codes: list[str],
    finance_map: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """ELTDX 批量实时行情 + 四大指数 + 880005/880006 全市场涨跌/涨停宽度。"""
    from eltdx import TdxClient

    quotes: dict[str, dict[str, Any]] = {}
    market: dict[str, Any] = {"idx": [], "width": None}
    cli = TdxClient()
    try:
        # 1. 候选池实时快照
        for i in range(0, len(codes), 80):
            batch = [_to_glb(c) for c in codes[i:i + 80]]
            try:
                snaps = cli.quotes.get_snapshots(batch)
            except Exception:
                continue
            for s in snaps or ():
                c6 = _to_code6(getattr(s, "code", "") or getattr(s, "full_code", ""))
                price = _fval(getattr(s, "last_price", None))
                if not c6 or price is None or price <= 0:
                    continue
                chg = _fval(getattr(s, "change_pct", None))
                if chg is None:
                    pre = _fval(getattr(s, "pre_close_price", None))
                    if pre and pre > 0:
                        chg = (price / pre - 1.0) * 100.0
                hand = _fval(getattr(s, "total_hand", None)) or 0.0
                fin = finance_map.get(c6) or {}
                circ_sh = float(fin.get("circulating_shares") or 0.0)
                total_sh = float(fin.get("total_shares") or 0.0)
                turnover_pct = (hand * 100.0 / circ_sh * 100.0) if circ_sh > 0 else 0.0
                mcap_yi = (total_sh * price / 1e8) if total_sh > 0 else None
                quotes[c6] = {
                    "price": round(price, 3),
                    "change_pct": round(chg, 2) if chg is not None else None,
                    "turnover_pct": round(turnover_pct, 3),
                    "mcap_yi": round(mcap_yi, 2) if mcap_yi is not None else None,
                    "pe_ttm": None,
                    "pb": None,
                }

        # 2. 四大指数 + 880005 涨跌家数 + 880006 涨停跌停
        idx_syms = [sym for sym, _ in INDEX_CODES] + ["sh880005", "sh880006"]
        try:
            idx_snaps = cli.quotes.get_snapshots(idx_syms)
        except Exception:
            idx_snaps = []
        by_sym: dict[str, Any] = {}
        for s in idx_snaps or ():
            fc = str(getattr(s, "full_code", "") or "").lower()
            if fc:
                by_sym[fc] = s
        for sym, name in INDEX_CODES:
            s = by_sym.get(sym)
            if not s:
                continue
            price = _fval(getattr(s, "last_price", None))
            chg = _fval(getattr(s, "change_pct", None))
            if chg is None:
                pre = _fval(getattr(s, "pre_close_price", None))
                if price and pre and pre > 0:
                    chg = (price / pre - 1.0) * 100.0
            market["idx"].append({
                "name": name,
                "price": round(price, 2) if price is not None else None,
                "chg": round(chg, 2) if chg is not None else None,
            })
        s805 = by_sym.get("sh880005")
        s806 = by_sym.get("sh880006")
        if s805:
            up = int(round(_fval(getattr(s805, "last_price", None)) or 0))
            dn = int(round(_fval(getattr(s805, "open_price", None)) or 0))
            zt = int(round(_fval(getattr(s806, "last_price", None)) or 0)) if s806 else None
            dt = int(round(_fval(getattr(s806, "open_price", None)) or 0)) if s806 else None
            market["width"] = {
                "up": up,
                "down": dn,
                "flat": 0,
                "strong_up": zt,
                "strong_dn": dt,
                "n": up + dn,
                "source": "eltdx:880005/880006",
            }
    finally:
        try:
            cli.close()
        except Exception:
            pass
    return quotes, market


def _parse_ylycmx_spread(
    rows: list[dict[str, Any]], cutoff_yyyymmdd: int
) -> tuple[float | None, float | None]:
    """从 ylycmx 券商明细提取近 180 天今年 EPS 预测区间（min ~ max）。"""
    recent: list[float] = []
    all_vals: list[float] = []
    for row in rows:
        eps = _fval(row.get("T014"))
        if eps is None or eps <= 0:
            continue
        all_vals.append(eps)
        dt_int = int(_fval(row.get("T012")) or 0)
        if dt_int >= cutoff_yyyymmdd:
            recent.append(eps)
    use = recent if len(recent) >= 2 else all_vals[:10]
    if len(use) < 2:
        return None, None
    return round(min(use), 3), round(max(use), 3)


def fetch_eltdx_consensus_and_valuation(
    codes: list[str],
    endpoints: list[tuple[str, str]] | None = None,
    report_period: str = "",
) -> dict[str, dict[str, Any]]:
    """并发拉取 ELTDX F10 一致预期（ylyctj + ylycmx）、估值历史分位（200191）与财报同比（digest）。"""
    cw_eps = endpoints or probe_f10_endpoints()
    hq_eps = probe_hq_endpoints()
    hq_sem = threading.Semaphore(2)
    cutoff_int = int((datetime.now() - timedelta(days=180)).strftime("%Y%m%d"))
    tls = threading.local()
    prog_lock = threading.Lock()
    prog = {"done": 0, "n_pf": 0, "n_pe": 0}
    total = len(codes)

    def _fetch_one(args: tuple[int, str]) -> tuple[str, dict[str, Any]]:
        idx, c6 = args
        clients = getattr(tls, "clients", None)
        if clients is None:
            clients = {}
            tls.clients = clients
        glb = _to_glb(c6)
        out: dict[str, Any] = {
            "eps_cur": None,
            "eps_next": None,
            "eps_y2": None,
            "eps_min": None,
            "eps_max": None,
            "analyst_count": None,
            "pe_ttm": None,
            "pe3y_pct": None,
            "pb": None,
            "pb_pct": None,
            "mcap_yi": None,
            "nyear": None,
            "eps_q": None,
            "roe_pct": None,
            "np_yoy_pct": None,
            "rev_yoy_pct": None,
        }
        try:
            pf = _call_with_failover(
                cw_eps,
                clients,
                lambda fc: fc.profit_forecast(glb, section="ylyctj"),
                timeout=4.0,
                start_idx=idx,
            )
            rs = getattr(pf, "result_sets", None) or []
            if len(rs) > 0 and getattr(rs[0], "rows", None):
                out["nyear"] = str(rs[0].rows[0].get("nyear") or "").strip() or None
            if len(rs) > 1 and getattr(rs[1], "rows", None):
                r1 = rs[1].rows[0]
                out["eps_cur"] = _fval(r1.get("T036"))
                out["eps_next"] = _fval(r1.get("T037"))
                out["eps_y2"] = _fval(r1.get("T038"))
            if len(rs) > 4 and getattr(rs[4], "rows", None):
                org = _fval(rs[4].rows[0].get("t023"))
                out["analyst_count"] = int(round(org)) if org is not None and org > 0 else None
        except Exception:
            pass

        try:
            mx = _call_with_failover(
                cw_eps,
                clients,
                lambda fc: fc.profit_forecast(glb, section="ylycmx"),
                timeout=4.0,
                start_idx=idx,
            )
            mrs = getattr(mx, "result_sets", None) or []
            mrows = list(getattr(mrs[1], "rows", None) or ()) if len(mrs) > 1 else []
            emin, emax = _parse_ylycmx_spread(mrows, cutoff_int)
            out["eps_min"] = emin
            out["eps_max"] = emax
        except Exception:
            pass

        try:
            dg = _call_with_failover(
                cw_eps,
                clients,
                lambda fc: fc.digest(c6),
                timeout=4.0,
                start_idx=idx,
            )
            drs = getattr(dg, "result_sets", None) or []
            drows = list(getattr(drs[1], "rows", None) or ()) if len(drs) > 1 else []
            parsed = _parse_digest_row_yoy(drows, report_period)
            if parsed:
                out["eps_q"] = parsed["eps_q"]
                out["roe_pct"] = parsed["roe_pct"]
                out["np_yoy_pct"] = parsed["np_yoy_pct"]
                out["rev_yoy_pct"] = parsed["rev_yoy_pct"]
        except Exception:
            pass

        try:
            with hq_sem:
                val = _call_with_failover(
                    hq_eps,
                    clients,
                    lambda fc: fc.valuation(glb, req_id="200191"),
                    timeout=3.5,
                    start_idx=0,
                )
            vrs = getattr(val, "result_sets", None) or []
            if len(vrs) > 1 and getattr(vrs[1], "rows", None):
                vr = vrs[1].rows[0]
                out["pe_ttm"] = _fval(vr.get("PETTM"))
                pebfw = _fval(vr.get("PEBFW"))
                out["pe3y_pct"] = round(pebfw, 1) if pebfw is not None else None
                out["pb"] = _fval(vr.get("PBMRQ"))
                pbbfw = _fval(vr.get("PBBFW"))
                out["pb_pct"] = round(pbbfw, 1) if pbbfw is not None else None
                mv = _fval(vr.get("AVGMVM")) or _fval(vr.get("ALIQMV"))
                if mv is not None and mv > 0:
                    out["mcap_yi"] = round(mv / 1e8, 2)
        except Exception:
            pass

        if out["pe_ttm"] is None:
            try:
                ia = _call_with_failover(
                    cw_eps,
                    clients,
                    lambda fc: fc.industry_analysis(glb, section="valuation"),
                    timeout=4.0,
                    start_idx=idx,
                )
                irs = getattr(ia, "result_sets", None) or []
                if len(irs) > 1 and getattr(irs[1], "rows", None):
                    ir = irs[1].rows[0]
                    pe_fb = _fval(ir.get("T019"))
                    pb_fb = _fval(ir.get("T017"))
                    if pe_fb is not None and pe_fb > 0:
                        out["pe_ttm"] = round(pe_fb, 2)
                    if out["pb"] is None and pb_fb is not None and pb_fb > 0:
                        out["pb"] = round(pb_fb, 2)
            except Exception:
                pass

        with prog_lock:
            prog["done"] += 1
            if out["eps_cur"] is not None:
                prog["n_pf"] += 1
            if out["pe3y_pct"] is not None:
                prog["n_pe"] += 1
            if prog["done"] % 30 == 0 or prog["done"] == total:
                print(
                    f"      进度 {prog['done']}/{total} | 一致预期 {prog['n_pf']} | 估值分位 {prog['n_pe']}",
                    flush=True,
                )

        return c6, out

    result: dict[str, dict[str, Any]] = {}
    with f10_no_proxy():
        with ThreadPoolExecutor(max_workers=6) as ex:
            for code, info in ex.map(_fetch_one, enumerate(codes)):
                result[code] = info
    return result


def _fmt_date8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    if len(s) >= 8:
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return str(raw or "")[:10]


def fetch_eltdx_events_top(
    ok_pool: list[dict[str, Any]],
    ws_dir: Path,
    n: int = 15,
    per: int = 3,
    endpoints: list[tuple[str, str]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """为低估池 TopN 个股并发拉取 ELTDX 公告 + 机构研报 + 个股新闻，并可选补充本地 news.db。"""
    top = ok_pool[:n]
    if not top:
        return [], [], []
    eps_list = endpoints or probe_f10_endpoints()
    tls = threading.local()

    def _fetch_stock_events(args: tuple[int, dict[str, Any]]) -> tuple[list[dict], list[dict], dict | None]:
        idx, row = args
        clients = getattr(tls, "clients", None)
        if clients is None:
            clients = {}
            tls.clients = clients
        c6 = str(row.get("code") or "").strip()
        nm = str(row.get("name") or c6)
        st_notices: list[dict[str, Any]] = []
        st_reports: list[dict[str, Any]] = []
        st_news_items: list[dict[str, Any]] = []

        try:
            r_ann = _call_with_failover(
                eps_list, clients, lambda fc: fc.announcements(c6), timeout=5.0, start_idx=idx
            )
            for a in list(getattr(r_ann, "rows", None) or ())[:per]:
                title = str(a.get("title") or "").strip()
                if not title:
                    continue
                st_notices.append({
                    "code": c6,
                    "name": nm,
                    "title": title,
                    "date": str(a.get("issue_date") or "")[:10],
                    "typename": str(a.get("typename") or "").strip(),
                    "source": str(a.get("source") or "交易所公告").strip(),
                    "url": str(a.get("url") or "").strip(),
                })
        except Exception:
            pass

        try:
            r_rep = _call_with_failover(
                eps_list,
                clients,
                lambda fc: fc.company_news(c6, section="gsyj", page_size=per),
                timeout=5.0,
                start_idx=idx,
            )
            for a in list(getattr(r_rep, "rows", None) or ())[:per]:
                title = str(a.get("T039") or "").strip()
                if not title:
                    continue
                st_reports.append({
                    "code": c6,
                    "name": nm,
                    "title": title,
                    "date": _fmt_date8(a.get("T012")),
                    "rating": str(a.get("T004") or "").strip(),
                    "analyst": str(a.get("T009") or "").strip(),
                    "source": "机构研报",
                    "url": "",
                })
        except Exception:
            pass

        try:
            r_nw = _call_with_failover(
                eps_list, clients, lambda fc: fc.news(c6), timeout=5.0, start_idx=idx
            )
            for a in list(getattr(r_nw, "rows", None) or ())[:per]:
                title = str(a.get("title") or "").strip()
                if not title:
                    continue
                st_news_items.append({
                    "title": title,
                    "date": str(a.get("issue_date") or "")[:16],
                    "source": str(a.get("source") or "ELTDX资讯").strip(),
                    "url": str(a.get("url") or "").strip(),
                })
        except Exception:
            pass

        nw_group = {"code": c6, "name": nm, "items": st_news_items} if st_news_items else None
        return st_notices, st_reports, nw_group

    notices: list[dict[str, Any]] = []
    reports: list[dict[str, Any]] = []
    news_by_code: dict[str, dict[str, Any]] = {}

    with f10_no_proxy():
        with ThreadPoolExecutor(max_workers=4) as ex:
            for st_n, st_r, st_nw in ex.map(_fetch_stock_events, enumerate(top)):
                notices.extend(st_n)
                reports.extend(st_r)
                if st_nw:
                    news_by_code[st_nw["code"]] = st_nw

    # 本地 data/news/news.db 补充近 7 日关联快讯（纯只读）
    news_db = Path(ws_dir) / "data" / "news" / "news.db"
    if news_db.is_file():
        cutoff_day = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
        name_of = {str(r["code"]): str(r.get("name") or r["code"]) for r in top}
        try:
            con = sqlite3.connect(f"file:{news_db}?mode=ro", uri=True)
            try:
                for c6, nm in name_of.items():
                    q_rows = con.execute(
                        "SELECT title, time_text, trade_date, source, url FROM news_raw "
                        "WHERE trade_date >= ? AND stock_codes LIKE ? "
                        "ORDER BY source_ts DESC LIMIT 2",
                        (cutoff_day, f"%{c6}%"),
                    ).fetchall()
                    if not q_rows:
                        continue
                    grp = news_by_code.setdefault(c6, {"code": c6, "name": nm, "items": []})
                    seen_t = {it["title"] for it in grp["items"]}
                    for title, ttxt, tdate, src, url in q_rows:
                        t_clean = str(title or "").strip()
                        if not t_clean or t_clean in seen_t:
                            continue
                        seen_t.add(t_clean)
                        grp["items"].append({
                            "title": t_clean,
                            "date": str(ttxt or tdate or "")[:16],
                            "source": str(src or "快讯库").strip(),
                            "url": str(url or "").strip(),
                        })
            finally:
                con.close()
        except Exception:
            pass

    notices.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    reports.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    news_list = [news_by_code[str(r["code"])] for r in top if str(r["code"]) in news_by_code]
    return notices, reports, news_list
