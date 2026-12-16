#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ELTDX + 本地已有数据源统一取数层（供 peg_dashboard.py 消费）。"""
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

F10_CWSERV_HOSTS: tuple[str, ...] = ("page2.tdx.com.cn", "page3.tdx.com.cn", "page1.tdx.com.cn", "static.tdx.com.cn")
F10_HQSERV_HOSTS: tuple[str, ...] = ("static.tdx.com.cn",)
F10_HOSTS = ("page1.tdx.com.cn", "page2.tdx.com.cn", "page3.tdx.com.cn", "static.tdx.com.cn", "hot.icfqs.com", "49.232.135.168")
_EXTRA_NO_PROXY_HOSTS: set[str] = set()
F10_ENDPOINTS: list[tuple[str, str]] = [(f"http://{h}:7615/TQLEX", h) for h in F10_CWSERV_HOSTS]
INDEX_CODES: list[tuple[str, str]] = [("sh000001", "上证指数"), ("sz399001", "深证成指"), ("sz399006", "创业板指"), ("sh000300", "沪深300")]
_Q_MAP = {3: ("03-31", "一季报"), 6: ("06-30", "中报"), 9: ("09-30", "三季报"), 12: ("12-31", "年报")}
_PROXY_LOCK = threading.RLock()


def is_eltdx_available() -> bool:
    try:
        import eltdx  # noqa: F401
        return True
    except Exception:
        return False


def _to_glb(code6: str) -> str:
    c = str(code6 or "").strip()
    if c.startswith(("sh", "sz", "bj")):
        return c
    return f"{'sh' if c.startswith(('6', '9')) else ('bj' if c.startswith(('4', '8')) else 'sz')}{c}"


def _to_code6(raw: str) -> str:
    s = str(raw or "").strip().split(".", 1)[0]
    return s[2:] if s.lower().startswith(("sh", "sz", "bj")) else s


def _fval(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def _rs_rows(resp: Any, idx: int = 1) -> list[dict[str, Any]]:
    rs = getattr(resp, "result_sets", None) or []
    return list(getattr(rs[idx], "rows", None) or ()) if len(rs) > idx else []


@contextlib.contextmanager
def f10_no_proxy(extra_hosts: Sequence[str] = ()):
    with _PROXY_LOCK:
        saved = {k: os.environ.get(k) for k in ("no_proxy", "NO_PROXY")}
        parts = [p.strip() for p in (saved.get("no_proxy") or saved.get("NO_PROXY") or "").split(",") if p.strip()]
        low = {p.lower() for p in parts}
        added = []
        for h in (*F10_HOSTS, *sorted(_EXTRA_NO_PROXY_HOSTS), *extra_hosts):
            hs = str(h or "").strip()
            if hs and hs.lower() not in low:
                low.add(hs.lower())
                added.append(hs)
        if added:
            merged = ",".join(parts + added)
            os.environ["no_proxy"] = os.environ["NO_PROXY"] = merged
        try:
            yield
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def _resolve_ipv4_endpoints(hosts: Sequence[str]) -> list[tuple[str, str]]:
    resolved, seen = [], set()
    for host in hosts:
        h = str(host or "").strip()
        if not h:
            continue
        target = h
        try:
            if (ip := socket.gethostbyname(h)):
                target = ip
                _EXTRA_NO_PROXY_HOSTS.add(ip)
        except Exception:
            pass
        _EXTRA_NO_PROXY_HOSTS.add(h)
        if target not in seen:
            seen.add(target)
            resolved.append((f"http://{target}:7615/TQLEX", h))
    return resolved


def _make_f10_client(base_url: str, host: str, timeout: float = 8.0):
    from eltdx import F10Client

    return F10Client(base_url=base_url, timeout=timeout, **({"headers": {"Host": host}} if host else {}))


def probe_f10_endpoints(timeout: float = 3.0) -> list[tuple[str, str]]:
    cands = _resolve_ipv4_endpoints(F10_CWSERV_HOSTS) or list(F10_ENDPOINTS)
    ranked: list[tuple[float, str, str]] = []
    with f10_no_proxy():
        for base_url, host in cands:
            t0 = time.monotonic()
            try:
                if _rs_rows(_make_f10_client(base_url, host, timeout=timeout).profit_forecast("sh600519", section="ylyctj"), 1):
                    ranked.append((time.monotonic() - t0, base_url, host))
            except Exception:
                continue
    if not ranked:
        return cands
    ordered = [(b, h) for _, b, h in sorted(ranked, key=lambda x: x[0])]
    return ordered + [x for x in cands if x not in ordered]


def probe_hq_endpoints(timeout: float = 3.0) -> list[tuple[str, str]]:
    del timeout
    return _resolve_ipv4_endpoints(F10_HQSERV_HOSTS) or [("http://49.232.135.168:7615/TQLEX", "static.tdx.com.cn")]


def _call_with_failover(endpoints: list[tuple[str, str]], clients: dict[str, Any], fn: Callable[[Any], Any],
                        timeout: float = 5.0, start_idx: int = 0) -> Any:
    if not endpoints:
        return None
    shift = start_idx % len(endpoints)
    rotated = endpoints[shift:] + endpoints[:shift]
    attempts = rotated[:2] if len(endpoints) >= 2 else [rotated[0], rotated[0]]
    sleep_s = 0.0 if len(endpoints) >= 2 else 0.25
    last_err: Exception | None = None
    for idx, (base_url, host) in enumerate(attempts):
        if idx > 0 and sleep_s > 0:
            time.sleep(sleep_s)
        cli = clients.get(base_url) or clients.setdefault(base_url, _make_f10_client(base_url, host, timeout=timeout))
        try:
            return fn(cli)
        except Exception as exc:
            last_err = exc
    if last_err is not None:
        raise last_err
    return None


def load_local_industry_map(ws_dir: Path) -> dict[str, str]:
    db_path = Path(ws_dir) / "data" / "ths_board.db"
    if not db_path.is_file():
        return {}
    out: dict[str, str] = {}
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            for stock, bname in con.execute("SELECT m.stock, b.name FROM board_member m JOIN board b ON m.board_code = b.code WHERE b.sw_level = 2"):
                c6 = _to_code6(stock)
                if len(c6) == 6 and bname and c6 not in out:
                    out[c6] = str(bname).strip()
        finally:
            con.close()
    except Exception:
        return {}
    return out


def load_local_stock_names(ws_dir: Path) -> dict[str, str]:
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
    votes: Counter[tuple[int, int]] = Counter()
    for rec in records:
        q_raw, upd = _fval(getattr(rec, "bao_liu_2_raw_float", None)), getattr(rec, "updated_date", None)
        if q_raw is None or upd is None:
            continue
        qi, yr, mo = int(round(q_raw)), getattr(upd, "year", None), getattr(upd, "month", None)
        if qi in _Q_MAP and yr:
            votes[(yr - 1 if (qi == 12 and mo is not None and mo <= 6) else yr, qi)] += 1
    if not votes:
        yr = datetime.now().year
        return f"{yr}-09-30", f"{yr}-09-30（{yr}年 三季报）"
    (rep_yr, qi), _ = votes.most_common(1)[0]
    md, q_name = _Q_MAP[qi]
    return f"{rep_yr}-{md}", f"{rep_yr}-{md}（{rep_yr}年 {q_name}）"


def _parse_digest_row_yoy(rows: list[dict[str, Any]], target_rp: str) -> dict[str, Any] | None:
    if not rows:
        return None
    by_date: dict[str, dict[str, Any]] = {}
    for row in rows:
        d = str(row.get("T002") or "")[:10]
        if len(d) == 10 and d not in by_date:
            by_date[d] = row
    cur = by_date.get(target_rp) or rows[0]
    cur_rp = target_rp if target_rp in by_date else str(cur.get("T002") or "")[:10]
    if len(cur_rp) != 10:
        return None
    try:
        prev = by_date.get(f"{int(cur_rp[:4]) - 1}{cur_rp[4:]}")
    except ValueError:
        prev = None
    eps_q, roe_pct, rev_cur, np_cur = _fval(cur.get("T056")), _fval(cur.get("T064")), _fval(cur.get("T003")), _fval(cur.get("T019"))
    np_yoy = rev_yoy = None
    if prev:
        np_prev, rev_prev = _fval(prev.get("T019")), _fval(prev.get("T003"))
        if np_cur is not None and np_prev is not None and np_prev > 0:
            np_yoy = round((np_cur / np_prev - 1.0) * 100.0, 1)
        if rev_cur is not None and rev_prev is not None and rev_prev > 0:
            rev_yoy = round((rev_cur / rev_prev - 1.0) * 100.0, 1)
    return {"report_date": cur_rp, "eps_q": round(eps_q, 4) if eps_q is not None else None,
            "roe_pct": round(roe_pct, 1) if roe_pct is not None else None,
            "revenue": rev_cur, "np_yoy_pct": np_yoy, "rev_yoy_pct": rev_yoy}


def _quota_pick(items: list[dict[str, Any]], max_n: int, quota: int) -> list[dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        buckets[item.get("industry") or "未知"].append(item)
    for b in buckets.values():
        b.sort(key=lambda x: x.get("revenue") or 0.0, reverse=True)
    ptr, used, picked = defaultdict(int), defaultdict(int), []
    while len(picked) < max_n:
        best_ind = best_c = None
        for ind, b in buckets.items():
            if used[ind] < quota and ptr[ind] < len(b):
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
    ws_dir: Path, max_n: int, exclude_financial: bool, quota_ratio: float, quota_min: int,
    strategy_params: dict[str, Any], is_excluded_fn: Callable[[str, str], bool],
    is_fin_ind_fn: Callable[[str], bool], endpoints: list[tuple[str, str]] | None = None,
) -> tuple[list[dict[str, Any]], str, str, dict[str, dict[str, Any]], dict[str, Any]]:
    from eltdx import TdxClient

    t0 = time.time()
    names_map, ind_map = load_local_stock_names(ws_dir), load_local_industry_map(ws_dir)
    cli = TdxClient()
    all_recs: list[Any] = []
    try:
        hs_codes = [
            c6 for raw in cli.codes.all_a_shares()
            if len(c6 := _to_code6(raw)) == 6 and c6.isdigit()
            and not is_excluded_fn(names_map.get(c6, c6), c6)
            and not (exclude_financial and is_fin_ind_fn(ind_map.get(c6, "未知")))
        ]
        for i in range(0, len(hs_codes), 400):
            try:
                all_recs.extend(getattr(cli.corporate.finance_batch(hs_codes[i:i + 400]), "records", None) or ())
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
    eps_min, roe_min = float(strategy_params.get("eps_min", 0.1)), float(strategy_params.get("roe_min_pct", 3.0))
    finance_map: dict[str, dict[str, Any]] = {}
    pre_cands: list[dict[str, Any]] = []
    for rec in all_recs:
        c6 = _to_code6(getattr(rec, "code", ""))
        if len(c6) != 6:
            continue
        eps = _fval(getattr(rec, "eps_raw", None))
        rev_y = (_fval(getattr(rec, "zhu_ying_shou_ru_raw_float", None)) or 0.0) * 1000.0
        np_y = _fval(getattr(rec, "net_profit_yuan", None))
        na_y = (_fval(getattr(rec, "jing_zi_chan_raw_float", None)) or 0.0) * 1000.0
        finance_map[c6] = {
            "total_shares": _fval(getattr(rec, "total_shares", None)) or 0.0,
            "circulating_shares": _fval(getattr(rec, "circulating_shares", None)) or 0.0,
            "eps_raw": eps, "rev_yuan": rev_y, "np_yuan": np_y or 0.0, "na_yuan": na_y,
        }
        if eps is None or eps <= eps_min or rev_y <= 0 or np_y is None or np_y <= 0:
            continue
        roe_approx = (np_y / na_y * 100.0) if na_y > 0 else 0.0
        if roe_approx > roe_min * 0.6:
            pre_cands.append({"code": c6, "name": names_map.get(c6, c6), "industry": ind_map.get(c6, "未知"),
                              "eps_q": round(eps, 4), "roe_pct": round(roe_approx, 1), "revenue": rev_y})

    picked = _quota_pick(pre_cands, max_n, max(quota_min, int(max_n * quota_ratio)))
    for item in picked:
        item.setdefault("np_yoy_pct", None)
        item.setdefault("rev_yoy_pct", None)
    stats = {"ok": bool(picked), "n_all": len(all_recs), "n_buf": len(pre_cands),
             "n_verified": len(picked), "n_picked": len(picked), "elapsed": round(time.time() - t0, 2)}
    return picked, report_period, report_label, finance_map, stats


def fetch_eltdx_quotes_and_market(codes: list[str], finance_map: dict[str, dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    from eltdx import TdxClient

    quotes: dict[str, dict[str, Any]] = {}
    market: dict[str, Any] = {"idx": [], "width": None}
    cli = TdxClient()
    try:
        for i in range(0, len(codes), 80):
            try:
                snaps = cli.quotes.get_snapshots([_to_glb(c) for c in codes[i:i + 80]]) or ()
            except Exception:
                continue
            for s in snaps:
                c6 = _to_code6(getattr(s, "code", "") or getattr(s, "full_code", ""))
                price = _fval(getattr(s, "last_price", None))
                if not c6 or price is None or price <= 0:
                    continue
                chg = _fval(getattr(s, "change_pct", None))
                if chg is None and (pre := _fval(getattr(s, "pre_close_price", None))) and pre > 0:
                    chg = (price / pre - 1.0) * 100.0
                fin = finance_map.get(c6) or {}
                circ_sh, total_sh = float(fin.get("circulating_shares") or 0.0), float(fin.get("total_shares") or 0.0)
                hand = _fval(getattr(s, "total_hand", None)) or 0.0
                quotes[c6] = {
                    "price": round(price, 3), "change_pct": round(chg, 2) if chg is not None else None,
                    "turnover_pct": round((hand * 100.0 / circ_sh * 100.0) if circ_sh > 0 else 0.0, 3),
                    "mcap_yi": round(total_sh * price / 1e8, 2) if total_sh > 0 else None,
                    "pe_ttm": None, "pb": None,
                }
        try:
            idx_snaps = cli.quotes.get_snapshots([sym for sym, _ in INDEX_CODES] + ["sh880005", "sh880006"]) or ()
        except Exception:
            idx_snaps = ()
        by_sym = {fc: s for s in idx_snaps if (fc := str(getattr(s, "full_code", "") or "").lower())}
        for sym, name in INDEX_CODES:
            if (s := by_sym.get(sym)):
                price, chg = _fval(getattr(s, "last_price", None)), _fval(getattr(s, "change_pct", None))
                if chg is None and price and (pre := _fval(getattr(s, "pre_close_price", None))) and pre > 0:
                    chg = (price / pre - 1.0) * 100.0
                market["idx"].append({"name": name, "price": round(price, 2) if price is not None else None,
                                      "chg": round(chg, 2) if chg is not None else None})
        if (s805 := by_sym.get("sh880005")):
            s806 = by_sym.get("sh880006")
            up, dn = int(round(_fval(getattr(s805, "last_price", None)) or 0)), int(round(_fval(getattr(s805, "open_price", None)) or 0))
            market["width"] = {
                "up": up, "down": dn, "flat": 0, "n": up + dn, "source": "eltdx:880005/880006",
                "strong_up": int(round(_fval(getattr(s806, "last_price", None)) or 0)) if s806 else None,
                "strong_dn": int(round(_fval(getattr(s806, "open_price", None)) or 0)) if s806 else None,
            }
    finally:
        try:
            cli.close()
        except Exception:
            pass
    return quotes, market


def _parse_ylycmx_spread(rows: list[dict[str, Any]], cutoff_yyyymmdd: int) -> tuple[float | None, float | None]:
    recent, all_vals = [], []
    for row in rows:
        if (eps := _fval(row.get("T014"))) is not None and eps > 0:
            all_vals.append(eps)
            if int(_fval(row.get("T012")) or 0) >= cutoff_yyyymmdd:
                recent.append(eps)
    use = recent if len(recent) >= 2 else all_vals[:10]
    return (round(min(use), 3), round(max(use), 3)) if len(use) >= 2 else (None, None)


def fetch_eltdx_consensus_and_valuation(codes: list[str], endpoints: list[tuple[str, str]] | None = None,
                                        report_period: str = "") -> dict[str, dict[str, Any]]:
    cw_eps, hq_eps, hq_sem = endpoints or probe_f10_endpoints(), probe_hq_endpoints(), threading.Semaphore(2)
    cutoff_int = int((datetime.now() - timedelta(days=180)).strftime("%Y%m%d"))
    tls, prog_lock, prog, total = threading.local(), threading.Lock(), {"done": 0, "n_pf": 0, "n_pe": 0}, len(codes)

    def _safe_call(eps, clients, fn, timeout, start_idx):
        try:
            return _call_with_failover(eps, clients, fn, timeout=timeout, start_idx=start_idx)
        except Exception:
            return None

    def _fetch_one(args: tuple[int, str]) -> tuple[str, dict[str, Any]]:
        idx, c6 = args
        clients = getattr(tls, "clients", None)
        if clients is None:
            clients = tls.clients = {}
        glb = _to_glb(c6)
        out: dict[str, Any] = dict.fromkeys(
            ("eps_cur", "eps_next", "eps_y2", "eps_min", "eps_max", "analyst_count", "pe_ttm", "pe3y_pct",
             "pb", "pb_pct", "mcap_yi", "nyear", "eps_q", "roe_pct", "np_yoy_pct", "rev_yoy_pct"), None
        )
        if (pf := _safe_call(cw_eps, clients, lambda fc: fc.profit_forecast(glb, section="ylyctj"), 4.0, idx)):
            if (r0 := _rs_rows(pf, 0)):
                out["nyear"] = str(r0[0].get("nyear") or "").strip() or None
            if (r1 := _rs_rows(pf, 1)):
                out.update({"eps_cur": _fval(r1[0].get("T036")), "eps_next": _fval(r1[0].get("T037")), "eps_y2": _fval(r1[0].get("T038"))})
            if (r4 := _rs_rows(pf, 4)):
                org = _fval(r4[0].get("t023"))
                out["analyst_count"] = int(round(org)) if org is not None and org > 0 else None
        if (mx := _safe_call(cw_eps, clients, lambda fc: fc.profit_forecast(glb, section="ylycmx"), 4.0, idx)):
            out["eps_min"], out["eps_max"] = _parse_ylycmx_spread(_rs_rows(mx, 1), cutoff_int)
        if (dg := _safe_call(cw_eps, clients, lambda fc: fc.digest(c6), 4.0, idx)):
            if (parsed := _parse_digest_row_yoy(_rs_rows(dg, 1), report_period)):
                for k in ("eps_q", "roe_pct", "np_yoy_pct", "rev_yoy_pct"):
                    out[k] = parsed[k]
        with hq_sem:
            val = _safe_call(hq_eps, clients, lambda fc: fc.valuation(glb, req_id="200191"), 3.5, 0)
        if val and (vr := _rs_rows(val, 1)):
            v0 = vr[0]
            pebfw, pbbfw = _fval(v0.get("PEBFW")), _fval(v0.get("PBBFW"))
            out.update({"pe_ttm": _fval(v0.get("PETTM")), "pe3y_pct": round(pebfw, 1) if pebfw is not None else None,
                        "pb": _fval(v0.get("PBMRQ")), "pb_pct": round(pbbfw, 1) if pbbfw is not None else None})
            if (mv := _fval(v0.get("AVGMVM")) or _fval(v0.get("ALIQMV"))) is not None and mv > 0:
                out["mcap_yi"] = round(mv / 1e8, 2)
        if out["pe_ttm"] is None and (ia := _safe_call(cw_eps, clients, lambda fc: fc.industry_analysis(glb, section="valuation"), 4.0, idx)):
            if (ir := _rs_rows(ia, 1)):
                if (pe_fb := _fval(ir[0].get("T019"))) is not None and pe_fb > 0:
                    out["pe_ttm"] = round(pe_fb, 2)
                if out["pb"] is None and (pb_fb := _fval(ir[0].get("T017"))) is not None and pb_fb > 0:
                    out["pb"] = round(pb_fb, 2)
        with prog_lock:
            prog["done"] += 1
            prog["n_pf"] += int(out["eps_cur"] is not None)
            prog["n_pe"] += int(out["pe3y_pct"] is not None)
            if prog["done"] % 30 == 0 or prog["done"] == total:
                print(f"      进度 {prog['done']}/{total} | 一致预期 {prog['n_pf']} | 估值分位 {prog['n_pe']}", flush=True)
        return c6, out

    with f10_no_proxy(), ThreadPoolExecutor(max_workers=6) as ex:
        return dict(ex.map(_fetch_one, enumerate(codes)))


def _fmt_date8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) >= 8 else str(raw or "")[:10]


def fetch_eltdx_events_top(ok_pool: list[dict[str, Any]], ws_dir: Path, n: int = 15, per: int = 3,
                           endpoints: list[tuple[str, str]] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    top = ok_pool[:n]
    if not top:
        return [], [], []
    eps_list, tls = endpoints or probe_f10_endpoints(), threading.local()

    def _fetch_stock_events(args: tuple[int, dict[str, Any]]) -> tuple[list[dict], list[dict], dict | None]:
        idx, row = args
        clients = getattr(tls, "clients", None)
        if clients is None:
            clients = tls.clients = {}
        c6, nm = str(row.get("code") or "").strip(), str(row.get("name") or "") or str(row.get("code") or "").strip()
        st_n, st_r, st_nw = [], [], []
        try:
            for a in list(getattr(_call_with_failover(eps_list, clients, lambda fc: fc.announcements(c6), 5.0, idx), "rows", None) or ())[:per]:
                if (t := str(a.get("title") or "").strip()):
                    st_n.append({"code": c6, "name": nm, "title": t, "date": str(a.get("issue_date") or "")[:10],
                                 "typename": str(a.get("typename") or "").strip(), "source": str(a.get("source") or "交易所公告").strip(), "url": str(a.get("url") or "").strip()})
        except Exception:
            pass
        try:
            for a in list(getattr(_call_with_failover(eps_list, clients, lambda fc: fc.company_news(c6, section="gsyj", page_size=per), 5.0, idx), "rows", None) or ())[:per]:
                if (t := str(a.get("T039") or "").strip()):
                    st_r.append({"code": c6, "name": nm, "title": t, "date": _fmt_date8(a.get("T012")),
                                 "rating": str(a.get("T004") or "").strip(), "analyst": str(a.get("T009") or "").strip(), "source": "机构研报", "url": ""})
        except Exception:
            pass
        try:
            for a in list(getattr(_call_with_failover(eps_list, clients, lambda fc: fc.news(c6), 5.0, idx), "rows", None) or ())[:per]:
                if (t := str(a.get("title") or "").strip()):
                    st_nw.append({"title": t, "date": str(a.get("issue_date") or "")[:16], "source": str(a.get("source") or "ELTDX资讯").strip(), "url": str(a.get("url") or "").strip()})
        except Exception:
            pass
        return st_n, st_r, ({"code": c6, "name": nm, "items": st_nw} if st_nw else None)

    notices, reports, news_by_code = [], [], {}
    with f10_no_proxy(), ThreadPoolExecutor(max_workers=4) as ex:
        for st_n, st_r, st_nw in ex.map(_fetch_stock_events, enumerate(top)):
            notices.extend(st_n)
            reports.extend(st_r)
            if st_nw:
                news_by_code[st_nw["code"]] = st_nw

    news_db = Path(ws_dir) / "data" / "news" / "news.db"
    if news_db.is_file():
        cutoff_day = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
        try:
            con = sqlite3.connect(f"file:{news_db}?mode=ro", uri=True)
            try:
                for r in top:
                    c6, nm = str(r["code"]), str(r.get("name") or r["code"])
                    q_rows = con.execute("SELECT title, time_text, trade_date, source, url FROM news_raw WHERE trade_date >= ? AND stock_codes LIKE ? ORDER BY source_ts DESC LIMIT 2",
                                         (cutoff_day, f"%{c6}%")).fetchall()
                    if not q_rows:
                        continue
                    grp = news_by_code.setdefault(c6, {"code": c6, "name": nm, "items": []})
                    seen_t = {it["title"] for it in grp["items"]}
                    for title, ttxt, tdate, src, url in q_rows:
                        if (tc := str(title or "").strip()) and tc not in seen_t:
                            seen_t.add(tc)
                            grp["items"].append({"title": tc, "date": str(ttxt or tdate or "")[:16], "source": str(src or "快讯库").strip(), "url": str(url or "").strip()})
            finally:
                con.close()
        except Exception:
            pass
    notices.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    reports.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    return notices, reports, [news_by_code[str(r["code"])] for r in top if str(r["code"]) in news_by_code]
