#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ELTDX + 本地已有数据源统一取数层（供 peg_dashboard.py 消费）。"""
from __future__ import annotations

import contextlib, os, socket, sys, threading, time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Sequence

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools._common import code6_to_full as _to_glb, read_json, ro_connect, safe_float as _fval  # noqa: E402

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

def _to_code6(raw: str) -> str:
    s = str(raw or "").strip().split(".", 1)[0]
    return s[2:] if s.lower().startswith(("sh", "sz", "bj")) else s

def _rs_rows(resp: Any, idx: int = 1) -> list[dict[str, Any]]:
    rs = getattr(resp, "result_sets", None) or []
    return list(getattr(rs[idx], "rows", None) or ()) if len(rs) > idx else []

@contextlib.contextmanager
def f10_no_proxy(extra_hosts: Sequence[str] = ()):
    with _PROXY_LOCK:
        saved = {k: os.environ.get(k) for k in ("no_proxy", "NO_PROXY")}
        parts = [p.strip() for p in (saved.get("no_proxy") or saved.get("NO_PROXY") or "").split(",") if p.strip()]
        low = {p.lower() for p in parts}
        added = [hs for h in (*F10_HOSTS, *sorted(_EXTRA_NO_PROXY_HOSTS), *extra_hosts) if (hs := str(h or "").strip()) and hs.lower() not in low and not low.add(hs.lower())]
        if added:
            os.environ["no_proxy"] = os.environ["NO_PROXY"] = ",".join(parts + added)
        try:
            yield
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

def _resolve_ipv4_endpoints(hosts: Sequence[str]) -> list[tuple[str, str]]:
    resolved, seen = [], set()
    for host in hosts:
        if not (h := str(host or "").strip()):
            continue
        target = h
        with contextlib.suppress(Exception):
            if (ip := socket.gethostbyname(h)):
                target = ip
                _EXTRA_NO_PROXY_HOSTS.add(ip)
        _EXTRA_NO_PROXY_HOSTS.add(h)
        if target not in seen:
            seen.add(target)
            resolved.append((f"http://{target}:7615/TQLEX", h))
    return resolved

def _make_f10_client(base_url: str, host: str, timeout: float = 8.0):
    from eltdx import F10Client
    return F10Client(base_url=base_url, timeout=timeout, **({"headers": {"Host": host}} if host else {}))

def probe_f10_endpoints(timeout: float = 3.0) -> list[tuple[str, str]]:
    cands, ranked = _resolve_ipv4_endpoints(F10_CWSERV_HOSTS) or list(F10_ENDPOINTS), []
    with f10_no_proxy():
        for base_url, host in cands:
            t0 = time.monotonic()
            with contextlib.suppress(Exception):
                if _rs_rows(_make_f10_client(base_url, host, timeout=timeout).profit_forecast("sh600519", section="ylyctj"), 1):
                    ranked.append((time.monotonic() - t0, base_url, host))
    ordered = [(b, h) for _, b, h in sorted(ranked)]
    return ordered + [x for x in cands if x not in ordered] if ordered else cands

def probe_hq_endpoints(timeout: float = 3.0) -> list[tuple[str, str]]:
    del timeout
    return _resolve_ipv4_endpoints(F10_HQSERV_HOSTS) or [("http://49.232.135.168:7615/TQLEX", "static.tdx.com.cn")]

def _call_with_failover(endpoints: list[tuple[str, str]], clients: dict[str, Any], fn: Callable[[Any], Any], timeout: float = 5.0, start_idx: int = 0) -> Any:
    if not endpoints:
        return None
    shift = start_idx % len(endpoints)
    rotated = endpoints[shift:] + endpoints[:shift]
    attempts, last_err = (rotated[:2] if len(endpoints) >= 2 else [rotated[0], rotated[0]]), None
    for idx, (base_url, host) in enumerate(attempts):
        if idx > 0 and len(endpoints) < 2:
            time.sleep(0.25)
        cli = clients.get(base_url) or clients.setdefault(base_url, _make_f10_client(base_url, host, timeout=timeout))
        try:
            return fn(cli)
        except Exception as exc:
            last_err = exc
    if last_err is not None:
        raise last_err
    return None

def _safe_call(eps, clients, fn, timeout: float, start_idx: int) -> Any:
    try:
        return _call_with_failover(eps, clients, fn, timeout=timeout, start_idx=start_idx)
    except Exception:
        return None

def load_local_industry_map(ws_dir: Path) -> dict[str, str]:
    db_path, out = Path(ws_dir) / "data" / "ths_board.db", {}
    if db_path.is_file():
        with contextlib.suppress(Exception), contextlib.closing(ro_connect(db_path)) as con:
            for stock, bname in con.execute("SELECT m.stock, b.name FROM board_member m JOIN board b ON m.board_code = b.code WHERE b.sw_level = 2"):
                if len(c6 := _to_code6(stock)) == 6 and bname and c6 not in out:
                    out[c6] = str(bname).strip()
    return out

def load_local_stock_names(ws_dir: Path) -> dict[str, str]:
    if not isinstance(raw := read_json(Path(ws_dir) / "data" / "stock_names.json"), dict):
        return {}
    src = raw.get("names") if isinstance(raw.get("names"), dict) else raw
    return {c6: name for k, v in src.items() if len(c6 := _to_code6(k)) == 6 and (name := (v.strip() if isinstance(v, str) else (str(v["name"]).strip() if isinstance(v, dict) and v.get("name") else "")))}

def _detect_quarter_from_records(records: list[Any]) -> tuple[str, str]:
    votes: Counter[tuple[int, int]] = Counter()
    for rec in records:
        q_raw, upd = _fval(getattr(rec, "bao_liu_2_raw_float", None)), getattr(rec, "updated_date", None)
        if q_raw is not None and upd is not None and (qi := int(round(q_raw))) in _Q_MAP and (yr := getattr(upd, "year", None)):
            mo = getattr(upd, "month", None)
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
        if len(d := str(row.get("T002") or "")[:10]) == 10 and d not in by_date:
            by_date[d] = row
    cur = by_date.get(target_rp) or rows[0]
    cur_rp = target_rp if target_rp in by_date else str(cur.get("T002") or "")[:10]
    if len(cur_rp) != 10:
        return None
    prev = by_date.get(f"{int(cur_rp[:4]) - 1}{cur_rp[4:]}") if cur_rp[:4].isdigit() else None
    eps_q, roe_pct, rev_cur, np_cur = (_fval(cur.get(k)) for k in ("T056", "T064", "T003", "T019"))
    _yoy = lambda cv, pk: round((cv / pv - 1.0) * 100.0, 1) if (prev and cv is not None and (pv := _fval(prev.get(pk))) and pv > 0) else None
    return {"report_date": cur_rp, "eps_q": round(eps_q, 4) if eps_q is not None else None, "roe_pct": round(roe_pct, 1) if roe_pct is not None else None, "revenue": rev_cur, "np_yoy_pct": _yoy(np_cur, "T019"), "rev_yoy_pct": _yoy(rev_cur, "T003")}

def _quota_pick(items: list[dict[str, Any]], max_n: int, quota: int) -> list[dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        buckets[item.get("industry") or "未知"].append(item)
    for b in buckets.values():
        b.sort(key=lambda x: x.get("revenue") or 0.0, reverse=True)
    ptr, used, picked = defaultdict(int), defaultdict(int), []
    while len(picked) < max_n and (cands := [(ind, b[ptr[ind]]) for ind, b in buckets.items() if used[ind] < quota and ptr[ind] < len(b)]):
        bi, bc = max(cands, key=lambda x: x[1].get("revenue") or 0.0)
        ptr[bi], used[bi] = ptr[bi] + 1, used[bi] + 1
        picked.append(bc)
    return picked

def fetch_eltdx_financial_screen(
    ws_dir: Path, max_n: int, exclude_financial: bool, quota_ratio: float, quota_min: int,
    strategy_params: dict[str, Any], is_excluded_fn: Callable[[str, str], bool],
    is_fin_ind_fn: Callable[[str], bool], endpoints: list[tuple[str, str]] | None = None,
) -> tuple[list[dict[str, Any]], str, str, dict[str, dict[str, Any]], dict[str, Any]]:
    from eltdx import TdxClient
    t0, names_map, ind_map, cli, all_recs = time.time(), load_local_stock_names(ws_dir), load_local_industry_map(ws_dir), TdxClient(), []
    try:
        hs_codes = [c6 for raw in cli.codes.all_a_shares() if len(c6 := _to_code6(raw)) == 6 and c6.isdigit() and not is_excluded_fn(names_map.get(c6, c6), c6) and not (exclude_financial and is_fin_ind_fn(ind_map.get(c6, "未知")))]
        for i in range(0, len(hs_codes), 400):
            with contextlib.suppress(Exception):
                all_recs.extend(getattr(cli.corporate.finance_batch(hs_codes[i : i + 400]), "records", None) or ())
    finally:
        with contextlib.suppress(Exception):
            cli.close()
    if not all_recs:
        return [], "", "", {}, {"ok": False, "n": 0, "elapsed": time.time() - t0}
    report_period, report_label = _detect_quarter_from_records(all_recs)
    eps_min, roe_min, finance_map, pre_cands = float(strategy_params.get("eps_min", 0.1)), float(strategy_params.get("roe_min_pct", 3.0)), {}, []
    for rec in all_recs:
        if len(c6 := _to_code6(getattr(rec, "code", ""))) != 6:
            continue
        eps, np_y = _fval(getattr(rec, "eps_raw", None)), _fval(getattr(rec, "net_profit_yuan", None))
        rev_y, na_y = (_fval(getattr(rec, "zhu_ying_shou_ru_raw_float", None)) or 0.0) * 1000.0, (_fval(getattr(rec, "jing_zi_chan_raw_float", None)) or 0.0) * 1000.0
        finance_map[c6] = {"total_shares": _fval(getattr(rec, "total_shares", None)) or 0.0, "circulating_shares": _fval(getattr(rec, "circulating_shares", None)) or 0.0, "eps_raw": eps, "rev_yuan": rev_y, "np_yuan": np_y or 0.0, "na_yuan": na_y}
        if eps and eps > eps_min and rev_y > 0 and np_y and np_y > 0 and (roe := (np_y / na_y * 100.0) if na_y > 0 else 0.0) > roe_min * 0.6:
            pre_cands.append({"code": c6, "name": names_map.get(c6, c6), "industry": ind_map.get(c6, "未知"), "eps_q": round(eps, 4), "roe_pct": round(roe, 1), "revenue": rev_y, "np_yoy_pct": None, "rev_yoy_pct": None})
    picked = _quota_pick(pre_cands, max_n, max(quota_min, int(max_n * quota_ratio)))
    return picked, report_period, report_label, finance_map, {"ok": bool(picked), "n_all": len(all_recs), "n_buf": len(pre_cands), "n_verified": len(picked), "n_picked": len(picked), "elapsed": round(time.time() - t0, 2)}

def _snap_chg(s: Any, price: float | None) -> float | None:
    chg = _fval(getattr(s, "change_pct", None))
    if chg is None and price and (pre := _fval(getattr(s, "pre_close_price", None))) and pre > 0:
        chg = (price / pre - 1.0) * 100.0
    return round(chg, 2) if chg is not None else None

def fetch_eltdx_quotes_and_market(codes: list[str], finance_map: dict[str, dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    from eltdx import TdxClient
    quotes, market, cli = {}, {"idx": [], "width": None}, TdxClient()
    try:
        for i in range(0, len(codes), 80):
            with contextlib.suppress(Exception):
                for s in cli.quotes.get_snapshots([_to_glb(c) for c in codes[i : i + 80]]) or ():
                    c6, price = _to_code6(getattr(s, "code", "") or getattr(s, "full_code", "")), _fval(getattr(s, "last_price", None))
                    if c6 and price and price > 0:
                        fin = finance_map.get(c6) or {}
                        circ_sh, total_sh, hand = float(fin.get("circulating_shares") or 0.0), float(fin.get("total_shares") or 0.0), _fval(getattr(s, "total_hand", None)) or 0.0
                        quotes[c6] = {"price": round(price, 3), "change_pct": _snap_chg(s, price), "turnover_pct": round((hand * 100.0 / circ_sh * 100.0) if circ_sh > 0 else 0.0, 3), "mcap_yi": round(total_sh * price / 1e8, 2) if total_sh > 0 else None, "pe_ttm": None, "pb": None}
        idx_snaps = ()
        with contextlib.suppress(Exception):
            idx_snaps = cli.quotes.get_snapshots([sym for sym, _ in INDEX_CODES] + ["sh880005", "sh880006"]) or ()
        by_sym = {fc: s for s in idx_snaps if (fc := str(getattr(s, "full_code", "") or "").lower())}
        for sym, name in INDEX_CODES:
            if (s := by_sym.get(sym)):
                price = _fval(getattr(s, "last_price", None))
                market["idx"].append({"name": name, "price": round(price, 2) if price is not None else None, "chg": _snap_chg(s, price)})
        if (s805 := by_sym.get("sh880005")):
            s806 = by_sym.get("sh880006")
            up, dn = int(round(_fval(getattr(s805, "last_price", None)) or 0)), int(round(_fval(getattr(s805, "open_price", None)) or 0))
            market["width"] = {"up": up, "down": dn, "flat": 0, "n": up + dn, "source": "eltdx:880005/880006", "strong_up": int(round(_fval(getattr(s806, "last_price", None)) or 0)) if s806 else None, "strong_dn": int(round(_fval(getattr(s806, "open_price", None)) or 0)) if s806 else None}
    finally:
        with contextlib.suppress(Exception):
            cli.close()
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

def fetch_eltdx_consensus_and_valuation(codes: list[str], endpoints: list[tuple[str, str]] | None = None, report_period: str = "") -> dict[str, dict[str, Any]]:
    cw_eps, hq_eps, hq_sem = endpoints or probe_f10_endpoints(), probe_hq_endpoints(), threading.Semaphore(2)
    cutoff_int = int((datetime.now() - timedelta(days=180)).strftime("%Y%m%d"))
    tls, prog_lock, prog, total = threading.local(), threading.Lock(), {"done": 0, "n_pf": 0, "n_pe": 0}, len(codes)
    _KEYS = ("eps_cur", "eps_next", "eps_y2", "eps_min", "eps_max", "analyst_count", "pe_ttm", "pe3y_pct", "pb", "pb_pct", "mcap_yi", "nyear", "eps_q", "roe_pct", "np_yoy_pct", "rev_yoy_pct")

    def _fetch_one(args: tuple[int, str]) -> tuple[str, dict[str, Any]]:
        idx, c6 = args
        clients = getattr(tls, "clients", None)
        if clients is None:
            clients = tls.clients = {}
        glb, out = _to_glb(c6), dict.fromkeys(_KEYS, None)
        if (pf := _safe_call(cw_eps, clients, lambda fc: fc.profit_forecast(glb, section="ylyctj"), 4.0, idx)):
            if (r0 := _rs_rows(pf, 0)):
                out["nyear"] = str(r0[0].get("nyear") or "").strip() or None
            if (r1 := _rs_rows(pf, 1)):
                out.update({"eps_cur": _fval(r1[0].get("T036")), "eps_next": _fval(r1[0].get("T037")), "eps_y2": _fval(r1[0].get("T038"))})
            if (r4 := _rs_rows(pf, 4)) and (org := _fval(r4[0].get("t023"))) and org > 0:
                out["analyst_count"] = int(round(org))
        if (mx := _safe_call(cw_eps, clients, lambda fc: fc.profit_forecast(glb, section="ylycmx"), 4.0, idx)):
            out["eps_min"], out["eps_max"] = _parse_ylycmx_spread(_rs_rows(mx, 1), cutoff_int)
        if (dg := _safe_call(cw_eps, clients, lambda fc: fc.digest(c6), 4.0, idx)) and (parsed := _parse_digest_row_yoy(_rs_rows(dg, 1), report_period)):
            out.update({k: parsed[k] for k in ("eps_q", "roe_pct", "np_yoy_pct", "rev_yoy_pct")})
        with hq_sem:
            val = _safe_call(hq_eps, clients, lambda fc: fc.valuation(glb, req_id="200191"), 3.5, 0)
        if val and (vr := _rs_rows(val, 1)):
            v0, pebfw, pbbfw = vr[0], _fval(vr[0].get("PEBFW")), _fval(vr[0].get("PBBFW"))
            out.update({"pe_ttm": _fval(v0.get("PETTM")), "pe3y_pct": round(pebfw, 1) if pebfw is not None else None, "pb": _fval(v0.get("PBMRQ")), "pb_pct": round(pbbfw, 1) if pbbfw is not None else None})
            if (mv := _fval(v0.get("AVGMVM")) or _fval(v0.get("ALIQMV"))) and mv > 0:
                out["mcap_yi"] = round(mv / 1e8, 2)
        if out["pe_ttm"] is None and (ia := _safe_call(cw_eps, clients, lambda fc: fc.industry_analysis(glb, section="valuation"), 4.0, idx)) and (ir := _rs_rows(ia, 1)):
            if (pe_fb := _fval(ir[0].get("T019"))) and pe_fb > 0:
                out["pe_ttm"] = round(pe_fb, 2)
            if out["pb"] is None and (pb_fb := _fval(ir[0].get("T017"))) and pb_fb > 0:
                out["pb"] = round(pb_fb, 2)
        with prog_lock:
            prog["done"], prog["n_pf"], prog["n_pe"] = prog["done"] + 1, prog["n_pf"] + int(out["eps_cur"] is not None), prog["n_pe"] + int(out["pe3y_pct"] is not None)
            if prog["done"] % 30 == 0 or prog["done"] == total:
                print(f"      进度 {prog['done']}/{total} | 一致预期 {prog['n_pf']} | 估值分位 {prog['n_pe']}", flush=True)
        return c6, out

    with f10_no_proxy(), ThreadPoolExecutor(max_workers=6) as ex:
        return dict(ex.map(_fetch_one, enumerate(codes)))

def _fmt_date8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) >= 8 else str(raw or "")[:10]

def fetch_eltdx_events_top(ok_pool: list[dict[str, Any]], ws_dir: Path, n: int = 15, per: int = 3, endpoints: list[tuple[str, str]] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    if not (top := ok_pool[:n]):
        return [], [], []
    eps_list, tls = endpoints or probe_f10_endpoints(), threading.local()

    def _fetch_stock_events(args: tuple[int, dict[str, Any]]):
        idx, row = args
        clients = getattr(tls, "clients", None)
        if clients is None:
            clients = tls.clients = {}
        c6, nm = str(row.get("code") or "").strip(), str(row.get("name") or "") or str(row.get("code") or "").strip()
        _rows = lambda fn: list(getattr(_safe_call(eps_list, clients, fn, 5.0, idx), "rows", None) or ())[:per]
        st_n = [{"code": c6, "name": nm, "title": t, "date": str(a.get("issue_date") or "")[:10], "typename": str(a.get("typename") or "").strip(), "source": str(a.get("source") or "交易所公告").strip(), "url": str(a.get("url") or "").strip()} for a in _rows(lambda fc: fc.announcements(c6)) if (t := str(a.get("title") or "").strip())]
        st_r = [{"code": c6, "name": nm, "title": t, "date": _fmt_date8(a.get("T012")), "rating": str(a.get("T004") or "").strip(), "analyst": str(a.get("T009") or "").strip(), "source": "机构研报", "url": ""} for a in _rows(lambda fc: fc.company_news(c6, section="gsyj", page_size=per)) if (t := str(a.get("T039") or "").strip())]
        st_nw = [{"title": t, "date": str(a.get("issue_date") or "")[:16], "source": str(a.get("source") or "ELTDX资讯").strip(), "url": str(a.get("url") or "").strip()} for a in _rows(lambda fc: fc.news(c6)) if (t := str(a.get("title") or "").strip())]
        return st_n, st_r, ({"code": c6, "name": nm, "items": st_nw} if st_nw else None)

    notices, reports, news_by_code = [], [], {}
    with f10_no_proxy(), ThreadPoolExecutor(max_workers=4) as ex:
        for st_n, st_r, st_nw in ex.map(_fetch_stock_events, enumerate(top)):
            notices.extend(st_n)
            reports.extend(st_r)
            if st_nw:
                news_by_code[st_nw["code"]] = st_nw
    if (news_db := Path(ws_dir) / "data" / "news" / "news.db").is_file():
        cutoff_day = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
        with contextlib.suppress(Exception), contextlib.closing(ro_connect(news_db)) as con:
            for r in top:
                c6, nm = str(r["code"]), str(r.get("name") or r["code"])
                if not (q_rows := con.execute("SELECT title, time_text, trade_date, source, url FROM news_raw WHERE trade_date >= ? AND stock_codes LIKE ? ORDER BY source_ts DESC LIMIT 2", (cutoff_day, f"%{c6}%")).fetchall()):
                    continue
                grp = news_by_code.setdefault(c6, {"code": c6, "name": nm, "items": []})
                seen_t = {it["title"] for it in grp["items"]}
                for title, ttxt, tdate, src, url in q_rows:
                    if (tc := str(title or "").strip()) and tc not in seen_t:
                        seen_t.add(tc)
                        grp["items"].append({"title": tc, "date": str(ttxt or tdate or "")[:16], "source": str(src or "快讯库").strip(), "url": str(url or "").strip()})
    notices.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    reports.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
    return notices, reports, [news_by_code[str(r["code"])] for r in top if str(r["code"]) in news_by_code]
