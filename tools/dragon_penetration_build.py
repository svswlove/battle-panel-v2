# -*- coding: utf-8 -*-
r"""dragon_penetration_build.py · 多指数龙队穿透率离线回补 / 日更 / 持仓审计工具。"""
from __future__ import annotations

import argparse, bisect, calendar, concurrent.futures, datetime as dt, io, json, math, os, re, shutil, ssl, struct, sys, time, urllib.request, xml.etree.ElementTree as ET, zipfile
from pathlib import Path
from typing import Any, Callable

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools._common import ROOT as PANEL_V2, default_ws, log, now_iso, now_str, read_json, resolve_path, safe_float, write_json_atomic

REGISTRY_PATH = PANEL_V2 / "config/dragon_etf_registry.json"

def configure_paths(ws_dir: str | Path | None = None, data_dir: str | Path | None = None, out_dir: str | Path | None = None) -> None:
    """按 命令行 > 环境变量 > 自动推导配置全部路径。"""
    ws = resolve_path(str(ws_dir) if ws_dir else None, default_ws())
    env_data, env_out = os.environ.get("PANEL_V2_DATA_DIR", "").strip(), os.environ.get("PANEL_V2_OUT_DIR", "").strip()
    data = resolve_path(str(data_dir) if data_dir else (env_data or None), ws / "data")
    p_out = Path(env_out).expanduser().resolve() if env_out else None
    out = Path(out_dir).expanduser().resolve() if out_dir else (
        data / "panel_v2/intraday" if (data_dir or p_out is None) else (p_out if p_out.name == "intraday" else p_out / "intraday"))
    cache = out / "penetration_cache"
    globals().update(
        WS=ws, DATA_DIR=data, OUT_DIR=out, OUT_PATH=out / "dragon_penetration_latest.json", CACHE_DIR=cache,
        CACHE_SSE_DIR=cache / "sse", CACHE_SZSE_DIR=cache / "szse", CACHE_PRICES_PATH=cache / "prices_eltdx.json",
        CACHE_LTSZ_PATH=cache / "em_rzrq_ltsz.json", CACHE_GMBD_PATH=cache / "em_gmbd.json", CACHE_L2_PATH=cache / "cah_l2_159915.json",
        PHASE1_SSE_CACHE=ws / "OH-Works/临时文件/_inbox/20261215_hs300_penetration/model/cache_sse",
        SZSE_ARCHIVE_DIR=data / "panel/etf_share_szse", ETF_SNAPSHOT_PATH=data / "panel/etf_snapshot_latest.json",
    )

configure_paths()

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
_hdr = lambda ref: {"User-Agent": _UA, "Referer": ref}
SSE_URL = "https://query.sse.com.cn/commonQuery.do?sqlId=COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L&STAT_DATE=%s&pageHelp.pageSize=2000&pageHelp.pageNo=1&pageHelp.beginPage=1&pageHelp.endPage=1"
SSE_HDR, SSE_ANCHORS, _SZSE_API = _hdr("https://www.sse.com.cn/"), ("510300", "510050"), "https://www.szse.cn/api/report/ShowReport"
SZSE_META_URL, SZSE_XLSX_URL = f"{_SZSE_API}/data?SHOWTYPE=JSON&CATALOGID=1945&TABKEY=tab1&PAGENO=1", f"{_SZSE_API}?SHOWTYPE=xlsx&CATALOGID=1945&TABKEY=tab1"
SZSE_HIST_XLSX_URL = f"{_SZSE_API}?SHOWTYPE=xlsx&CATALOGID=scsj_fund_jjgm&TABKEY=tab1&txtStart=%s&txtEnd=%s&jjlb=ETF"
SZSE_HDR, SZSE_MIN_COUNT, SZSE_HIST_MIN_COUNT = _hdr("https://www.szse.cn/market/product/list/etfList/index.html"), 500, 100
EM_HDR, EM_DATA_HDR = _hdr("https://fundf10.eastmoney.com/"), _hdr("https://data.eastmoney.com/rzrq/")
_EM_FUND_URL, _DATE_ISO_RE = "https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=%s&code=%s", re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CTX = ssl.create_default_context()
_CTX.check_hostname, _CTX.verify_mode = False, ssl.CERT_NONE
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=_CTX))
Q3_2023_ANCHOR_DATE, DEFAULT_START_DATE, ALL_A_FF_RATIO = "2023-09-28", "2023-12-01", 0.495
STYLE_LABELS = (("large", "大盘蓝筹"), ("mid", "中盘平衡"), ("small", "小盘流动性"), ("tech", "双创硬科技"))

def _http_get(url: str, headers: dict[str, str], timeout: int = 25) -> bytes:
    with _NO_PROXY_OPENER.open(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
        return resp.read()
def _http_json(url: str, headers: dict[str, str], timeout: int = 25) -> Any:
    return json.loads(_http_get(url, headers, timeout).decode("utf-8", "ignore"))
def _em_table_rows(url: str, timeout: int = 15) -> list[list[str]]:
    raw = _http_get(url, EM_HDR, timeout).decode("utf-8", "ignore")
    return [re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S) for tr in re.findall(r"<tr>(.*?)</tr>", raw, flags=re.S)]
def load_registry() -> dict[str, Any]:
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
def _nearest_le_date(dates: list[str], target: str) -> str | None:
    return dates[idx] if (idx := bisect.bisect_right(dates, target) - 1) >= 0 else None
def _parse_float(s: str) -> float | None:
    cleaned = re.sub(r"<[^>]+>", "", str(s or "")).replace(",", "").replace("%", "").strip()
    v = safe_float(cleaned) if cleaned not in ("", "---", "--", "-") else None
    return v if (v is not None and math.isfinite(v)) else None
def _write_sse_day(date_iso: str, data: dict[str, float]) -> None:
    write_json_atomic(CACHE_SSE_DIR / f"{date_iso}.json", {"date": date_iso, "source": "sse.commonQuery", "unit": "万份 (TOT_VOL, ÷1e4=亿份)", "count": len(data), "tot_vol_wan": data}, compact=True)
def _save_szse_archive(official_date: str, shares_yi: dict[str, float], archive_dir: Path, source: str = "szse.CATALOGID=1945") -> Path:
    return write_json_atomic(archive_dir / f"{official_date.replace('-', '')}.json", {"date": official_date, "source": source, "unit": "亿份", "count": len(shares_yi), "fetched_at": now_iso(), "shares_yi": {k: round(v, 4) for k, v in sorted(shares_yi.items())}}, indent=1)

def _retry(fn: Callable[[], tuple[bool, Any]], attempts: int, err_prefix: str, backoff=lambda i: min(10.0, 2.0**i)) -> Any:
    last_err = ""
    for i in range(attempts):
        try:
            ok, val = fn()
            if ok:
                return val
            last_err = str(val)
        except Exception as exc:
            last_err = f"{type(exc).__name__}:{str(exc)[:80]}"
        time.sleep(backoff(i))
    raise RuntimeError(f"{err_prefix}{last_err}")

def _run_pool(fn: Callable[[Any], Any], items: Any, max_workers: int) -> list[tuple[Any, Any, Exception | None]]:
    out: list[tuple[Any, Any, Exception | None]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(fn, it): it for it in items}
        for fut in concurrent.futures.as_completed(futs):
            try:
                out.append((futs[fut], fut.result(), None))
            except Exception as exc:
                out.append((futs[fut], None, exc))
    return out

def _interp_date_pts(pts: list[tuple[dt.date, float]], cur_dt: dt.date) -> float:
    if cur_dt <= pts[0][0]: return pts[0][1]
    if cur_dt >= pts[-1][0]: return pts[-1][1]
    idx = bisect.bisect_right([p[0] for p in pts], cur_dt) - 1
    (d0, v0), (d1, v1) = pts[idx], pts[idx + 1]
    return v0 + ((cur_dt - d0).days / span if (span := (d1 - d0).days) > 0 else 0.0) * (v1 - v0)

def import_phase1_sse_cache() -> int:
    CACHE_SSE_DIR.mkdir(parents=True, exist_ok=True)
    copied = 0
    for src in PHASE1_SSE_CACHE.glob("*.json") if PHASE1_SSE_CACHE.is_dir() else ():
        dst = CACHE_SSE_DIR / src.name
        if not dst.is_file() or dst.stat().st_size < 100: shutil.copy2(src, dst); copied += 1
    return copied

def fetch_sse_day_raw(date_iso: str, max_retries: int = 4) -> dict[str, float]:
    """拉取单日上交所全部 ETF 官方份额（TOT_VOL 单位=万份）。"""
    def _once() -> tuple[bool, Any]:
        js = _http_json(SSE_URL % date_iso, SSE_HDR, 25)
        rows = (js.get("pageHelp") or {}).get("data") or js.get("result") or []
        out = {c: v for r in rows if (c := str(r.get("SEC_CODE") or "").strip()) and (v := safe_float(r.get("TOT_VOL"))) is not None}
        return (True, out) if out else (False, "empty_rows")
    return _retry(_once, max_retries, f"SSE fetch failed {date_iso}: ")

def ensure_sse_cache(dates: list[str], max_workers: int = 5) -> dict[str, Any]:
    imported = import_phase1_sse_cache()
    todo = [d for d in dates if not ((p := CACHE_SSE_DIR / f"{d}.json").is_file() and p.stat().st_size > 100)]
    cached, fetched, failed = len(dates) - len(todo), 0, []
    log(f"[SSE] total={len(dates)}, imported={imported}, cached={cached}, todo={len(todo)}")
    for d, data, err in (_run_pool(lambda x: fetch_sse_day_raw(x, 4), todo, max_workers) if todo else ()):
        if err is None:
            _write_sse_day(d, data)
            fetched += 1
        else:
            failed.append(d)
            log(f"[SSE] FAIL {d}: {err}")
    return {"total": len(dates), "cached": cached, "fetched": fetched, "failed": sorted(failed)}

def load_sse_cache(dates: list[str]) -> dict[str, dict[str, float]]:
    return {d: {str(c): float(v) / 1e4 for c, v in doc["tot_vol_wan"].items()}
            for d in dates if isinstance(doc := read_json(CACHE_SSE_DIR / f"{d}.json"), dict) and isinstance(doc.get("tot_vol_wan"), dict)}

def load_szse_archives() -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for arch_dir in (SZSE_ARCHIVE_DIR, CACHE_SZSE_DIR):
        for p in sorted(arch_dir.glob("*.json")) if arch_dir.is_dir() else ():
            if isinstance(doc := read_json(p), dict) and doc.get("date") and isinstance(doc.get("shares_yi"), dict):
                out[doc["date"]] = {str(k): float(v) for k, v in doc["shares_yi"].items()}
    return out

def _norm_date_iso(raw: str) -> str:
    s = str(raw or "").strip()
    s = f"{s[:4]}-{s[4:6]}-{s[6:]}" if (len(s) == 8 and s.isdigit()) else s
    if not _DATE_ISO_RE.match(s):
        raise ValueError(f"非法日期格式: {raw!r}（需要 YYYY-MM-DD 或 YYYYMMDD）")
    dt.date.fromisoformat(s)
    return s

def _read_xlsx_rows(xlsx_bytes: bytes, label: str = "深交所 xlsx") -> list[dict[int, str]]:
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as zf:
        names = zf.namelist()
        shared = (["".join(t.text or "" for t in si.findall(".//m:t", ns)) for si in ET.fromstring(zf.read("xl/sharedStrings.xml")).findall("m:si", ns)] if "xl/sharedStrings.xml" in names else [])
        sheet = next((n for n in ("xl/worksheets/sheet1.xml", *sorted(names)) if n in names and n.startswith("xl/worksheets/sheet")), "")
        if not sheet:
            raise RuntimeError(f"{label} 缺少 worksheet")
        root = ET.fromstring(zf.read(sheet))
    rows: list[dict[int, str]] = []
    for row_el in root.findall(".//m:sheetData/m:row", ns):
        cells: dict[int, str] = {}
        for pos, c_el in enumerate(row_el.findall("m:c", ns)):
            letters = re.sub(r"[^A-Za-z]", "", c_el.attrib.get("r") or "").upper()
            ci = max(0, sum((ord(ch) - 64) * 26**i for i, ch in enumerate(reversed(letters))) - 1) if letters else pos
            ctype = c_el.attrib.get("t", "")
            val = ("".join(t.text or "" for t in c_el.findall(".//m:t", ns)) if ctype == "inlineStr" else
                   (shared[int(txt)] if (ctype == "s" and (txt := ((v_el.text or "") if (v_el := c_el.find("m:v", ns)) is not None else "")) and 0 <= int(txt) < len(shared))
                    else ((v_el.text or "") if (v_el := c_el.find("m:v", ns)) is not None else "")))
            cells[ci] = val.strip()
        if cells:
            rows.append(cells)
    return rows

def _parse_szse_rows(xlsx_bytes: bytes, label: str, by_date: bool) -> Any:
    if not (rows := _read_xlsx_rows(xlsx_bytes, label)):
        if not by_date: raise RuntimeError(f"{label} 内容为空")
        return {}
    hdr = rows[0]
    date_col, code_col = next((i for i, v in hdr.items() if "日期" in v), 0), next((i for i, v in hdr.items() if "代码" in v), 1 if by_date else 0)
    vol_col = next((i for i, v in hdr.items() if "规模" in v or "份" in v), 3)
    divisor, out = (1e4 if (by_date and "万份" in str(hdr.get(vol_col, ""))) else 1e8), {}
    for row in rows[1:]:
        code, v = row.get(code_col, "").strip(), safe_float(row.get(vol_col, "").replace(",", "").strip())
        if len(code) != 6 or not code.isdigit() or v is None: continue
        val = v / divisor
        if by_date:
            if _DATE_ISO_RE.match(d_raw := row.get(date_col, "").strip()) and val >= 0: out.setdefault(d_raw, {})[code] = val
        else: out[code] = val
    return out

def fetch_szse_hist_range(start_iso: str, end_iso: str, max_retries: int = 3) -> dict[str, dict[str, float]]:
    url = SZSE_HIST_XLSX_URL % (start_iso, end_iso)
    return _retry(lambda: ((True, _parse_szse_rows(raw, "深交所 scsj_fund_jjgm xlsx", True)) if (len(raw := _http_get(url, SZSE_HDR, 30)) > 200 and raw[:2] == b"PK") else (False, f"non_xlsx_len={len(raw)}")),
                  max_retries, f"SZSE scsj_fund_jjgm fetch failed {start_iso}..{end_iso}: ", lambda i: min(8.0, 2.0**i))

def _half_month_chunks(dates: list[str]) -> list[tuple[str, str]]:
    chunks: dict[tuple[int, int, int], tuple[str, str]] = {}
    for d in sorted(set(dates)):
        o = dt.date.fromisoformat(d)
        half = 0 if o.day <= 15 else 1
        chunks.setdefault((o.year, o.month, half), (dt.date(o.year, o.month, 1 if half == 0 else 16).isoformat(), dt.date(o.year, o.month, 15 if half == 0 else calendar.monthrange(o.year, o.month)[1]).isoformat()))
    return [chunks[k] for k in sorted(chunks)]

def ensure_szse_cache(dates: list[str], max_workers: int = 4) -> dict[str, Any]:
    CACHE_SZSE_DIR.mkdir(parents=True, exist_ok=True)
    todo = [d for d in dates if not ((p := CACHE_SZSE_DIR / f"{d.replace('-', '')}.json").is_file() and p.stat().st_size > 200
            and isinstance(doc := read_json(p), dict) and doc.get("source") == "szse.scsj_fund_jjgm" and int(doc.get("count") or 0) >= SZSE_HIST_MIN_COUNT)]
    cached, chunks, fetched_days, failed_chunks = len(dates) - len(todo), _half_month_chunks(todo), 0, []
    log(f"[SZSE] total={len(dates)}, cached={cached}, todo={len(todo)}, chunks={len(chunks)}")
    for sp, day_map, err in (_run_pool(lambda x: fetch_szse_hist_range(x[0], x[1], 3), chunks, max_workers) if chunks else ()):
        if err is None:
            for d_iso, sh_map in sorted(day_map.items()):
                if len(sh_map) >= SZSE_HIST_MIN_COUNT:
                    _save_szse_archive(d_iso, sh_map, CACHE_SZSE_DIR, source="szse.scsj_fund_jjgm")
                    fetched_days += 1
        else:
            failed_chunks.append(f"{sp[0]}..{sp[1]}")
            log(f"[SZSE] FAIL {sp[0]}..{sp[1]}: {err}")
    if chunks:
        log(f"[SZSE] done fetched_days={fetched_days}, failed_chunks={len(failed_chunks)}")
    return {"total": len(dates), "cached": cached, "fetched_days": fetched_days, "failed_chunks": sorted(failed_chunks)}

def fetch_szse_latest_standalone(archive_dir: Path | None = None) -> tuple[str, dict[str, float]]:
    waits = (1.0, 2.5, 5.0)
    def _meta() -> tuple[bool, Any]:
        sub = str(((_http_json(SZSE_META_URL, SZSE_HDR, 20) or [{}])[0].get("metadata") or {}).get("subname") or "").strip()
        if _DATE_ISO_RE.match(sub):
            dt.date.fromisoformat(sub)
            return True, sub
        return False, f"invalid_subname:{sub!r}"
    official_date = _retry(_meta, 3, "取深交所官方份额元数据日期失败：", lambda i: waits[i])
    shares = _retry(lambda: ((True, p) if len(p := _parse_szse_rows(_http_get(SZSE_XLSX_URL, SZSE_HDR, 30), "深交所 xlsx", False)) >= SZSE_MIN_COUNT else (False, f"too_few_rows:{len(p)}")),
                    3, "取深交所官方份额 xlsx 失败：", lambda i: waits[i])
    _save_szse_archive(official_date, shares, archive_dir or CACHE_SZSE_DIR)
    return official_date, shares

def load_or_fetch_prices(registry: dict[str, Any], start_date: str = "2023-09-20", end_date: str | None = None, force: bool = False) -> dict[str, Any]:
    all_syms = list(dict.fromkeys(["sh880008", *(s for idx in registry["indices"] for s in (([idx["tdx_code"]] if idx.get("tdx_code") else []) + [f"sh{c}" for c in idx["sh_etfs"]] + [f"sz{c}" for c in idx["sz_etfs"]]))]))
    if not force and isinstance(cached := read_json(CACHE_PRICES_PATH), dict) and (end_date is None or cached.get("last_date", "") >= end_date) and set(all_syms).issubset(cached.get("symbols", {})):
        return cached
    from eltdx import TdxClient
    client, t0, symbols_out = TdxClient(), time.perf_counter(), {}
    log(f"[eltdx] fetching unadjusted daily bars for {len(all_syms)} symbols...")
    for sym in all_syms:
        try:
            symbols_out[sym] = {d: {"close": round(float(b.close), 4), "amount": round(float(b.amount), 2)}
                                for b in client.bars.get(sym, period="day", count=800).bars
                                if (d := b.time.strftime("%Y-%m-%d")) >= start_date and (not end_date or d <= end_date)}
        except Exception as exc:
            log(f"[eltdx] WARN {sym}: {exc}")
            symbols_out[sym] = {}
    last_date = max(symbols_out.get("sh000300", {}), default="")
    doc = {"fetched_at": now_str(), "source": "eltdx.bars.get(period='day', unadjusted)", "last_date": last_date, "count": len(symbols_out), "symbols": symbols_out}
    write_json_atomic(CACHE_PRICES_PATH, doc, compact=True)
    log(f"[eltdx] done {len(symbols_out)} symbols in {time.perf_counter() - t0:.1f}s (last={last_date})")
    return doc

def load_or_fetch_em_ltsz(force: bool = False) -> dict[str, float]:
    if not force and isinstance(cached := read_json(CACHE_LTSZ_PATH), dict) and len(cached.get("ltsz_yi") or {}) > 500:
        return cached["ltsz_yi"]
    ltsz_yi: dict[str, float] = {}
    for page in (1, 2):
        url = f"https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPTA_RZRQ_LSHJ&columns=DIM_DATE,LTSZ&pageNumber={page}&pageSize=500&sortColumns=DIM_DATE&sortTypes=-1"
        try:
            for r in _retry(lambda u=url: (True, ((_http_json(u, EM_DATA_HDR, 20).get("result") or {}).get("data")) or []), 3, "", lambda i: 1.0 * (i + 1)):
                if len(d := str(r.get("DIM_DATE") or "")[:10]) == 10 and r.get("LTSZ") is not None:
                    ltsz_yi[d] = round(float(r["LTSZ"]) / 1e8, 2)
        except Exception as exc:
            log(f"[EM LTSZ] WARN page {page}: {exc}")
    if ltsz_yi:
        write_json_atomic(CACHE_LTSZ_PATH, {"fetched_at": now_str(), "source": "eastmoney.RPTA_RZRQ_LSHJ::LTSZ", "count": len(ltsz_yi), "ltsz_yi": dict(sorted(ltsz_yi.items()))}, compact=True)
        log(f"[EM LTSZ] fetched {len(ltsz_yi)} days ({min(ltsz_yi)}..{max(ltsz_yi)})")
    return ltsz_yi

def fetch_gmbd_one(code: str) -> list[dict[str, Any]]:
    url = f"{_EM_FUND_URL % ('gmbd', code)}&mode=0"
    try:
        return _retry(lambda: (True, sorted([
            {"date": d, "end_shares_yi": sh, "net_asset_yi": _parse_float(tds[4])}
            for tds in _em_table_rows(url, 15) if len(tds) >= 5 and _DATE_ISO_RE.match(d := re.sub(r"<[^>]+>", "", tds[0]).strip())
            and d[5:] in ("03-31", "06-30", "09-30", "12-31") and (sh := _parse_float(tds[3])) is not None
        ], key=lambda x: x["date"])), 3, "", lambda i: 0.8 * (i + 1))
    except Exception:
        return []

def load_or_fetch_gmbd(registry: dict[str, Any], force: bool = False) -> dict[str, list[dict[str, Any]]]:
    sz_codes = list(dict.fromkeys(c for idx in registry["indices"] for c in idx["sz_etfs"]))
    cached_doc = read_json(CACHE_GMBD_PATH) if not force else None
    cached: dict[str, list[dict[str, Any]]] = (cached_doc.get("gmbd") or {}) if isinstance(cached_doc, dict) else {}
    if not (todo := [c for c in sz_codes if c not in cached]):
        return cached
    log(f"[EM gmbd] fetching quarterly anchors for {len(todo)} SZSE ETFs...")
    t0 = time.perf_counter()
    for c, res, err in _run_pool(fetch_gmbd_one, todo, 6):
        cached[c] = res if err is None else []
        if err is not None:
            log(f"[EM gmbd] WARN {c}: {err}")
    write_json_atomic(CACHE_GMBD_PATH, {"fetched_at": now_str(), "source": "eastmoney.fundf10.gmbd", "count": len(cached), "gmbd": cached}, compact=True)
    log(f"[EM gmbd] done {len(todo)} ETFs in {time.perf_counter() - t0:.1f}s")
    return cached

def _parse_cah_88b(blob: bytes) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for off in range(0, (len(blob) // 88) * 88, 88):
        d_int, _vol, amt = struct.unpack_from("<IIf", blob, off)
        b = struct.unpack_from("<16H", blob, off + 0x2C)
        if amt <= 0 or d_int < 19900101 or sum(b) <= 0:
            continue
        net = (0.30 * ((b[0] - b[1]) + 0.20 * (b[4] - b[5])) + 0.70 * ((b[2] - b[3]) + 0.30 * (b[6] - b[7]) + 0.20 * (b[10] - b[11] + b[14] - b[15]))) * (amt / 50000.0)
        ds = str(d_int)
        out.append({"date": f"{ds[:4]}-{ds[4:6]}-{ds[6:8]}", "main_wan": net * 1e-4, "zc_pct": net / amt * 100.0})
    return sorted(out, key=lambda x: x["date"])

def load_or_fetch_cah_l2_159915(start_date: str, end_date: str, force: bool = False) -> dict[str, Any]:
    if not force and isinstance(cached := read_json(CACHE_L2_PATH), dict) and cached.get("series"):
        return cached
    _empty = lambda note: {"code": "159915", "name": "创业板ETF易方达", "note": note, "series": []}
    if not (tools_l2_dir := WS / "Hubagent/01/_tools").is_dir():
        return _empty("独立模式无 7709 .cah L2 辅线")
    if str(tools_l2_dir) not in sys.path:
        sys.path.insert(0, str(tools_l2_dir))
    try:
        import l2_mf  # noqa: PLC0415
        recs = _parse_cah_88b(l2_mf.fetch_cah_live("sz", "159915", records=1400))
    except Exception as exc:
        log(f"[L2 .cah] WARN sz159915 fetch failed: {exc}")
        return fallback if isinstance(fallback := read_json(CACHE_L2_PATH), dict) else _empty("7709 .cah L2主力资金暂不可用")
    rows, cum_yi = [], 0.0
    for r in (x for x in recs if start_date <= x["date"] <= end_date):
        main_yi = round(r["main_wan"] / 1e4, 3)
        cum_yi = round(cum_yi + main_yi, 3)
        rows.append({"d": r["date"], "main_yi": main_yi, "zc_pct": round(r["zc_pct"], 2), "cum_yi": cum_yi})
    doc = {"fetched_at": now_str(), **_empty("7709 .cah L2主力资金日频代理（亿元，仅作情绪与资金流辅线，不替代真实份额）"), "series": rows}
    write_json_atomic(CACHE_L2_PATH, doc, compact=True)
    log(f"[L2 .cah] sz159915 fetched {len(rows)} days")
    return doc

def detect_split_day_price_mults(codes: list[str], dates: list[str], exchange_shares: dict[str, dict[str, float]], prices: dict[str, dict[str, dict[str, float]]], prefix: str = "sh") -> dict[tuple[str, str], float]:
    mults: dict[tuple[str, str], float] = {}
    for c in codes:
        p_map = prices.get(f"{prefix}{c}") or {}
        for d_prev, d_cur, d_next in zip(dates, dates[1:], dates[2:]):
            p_cur, p_next = (p_map.get(d_cur) or {}).get("close"), (p_map.get(d_next) or {}).get("close")
            sh_prev, sh_cur = (exchange_shares.get(d_prev) or {}).get(c, 0.0), (exchange_shares.get(d_cur) or {}).get(c, 0.0)
            if p_cur and p_next and sh_prev > 0 and sh_cur > 0:
                px_j, sh_j = p_next / p_cur, sh_cur / sh_prev
                if (px_j > 1.75 and sh_j < 0.62) or (px_j < 0.58 and sh_j > 1.75):
                    mults[(c, d_cur)] = float(round(px_j) if px_j > 1 else (1.0 / round(1.0 / px_j)))
    return mults

def _compute_latest_summary(series: list[dict[str, Any]], latest_sh_aum: float, latest_sz_aum: float, latest_denom: float) -> dict[str, Any]:
    if not series:
        return {}
    last, p_cur, p_vals = series[-1], series[-1]["p"], [x["p"] for x in series if x.get("p") is not None]
    _chg = lambda k: round(p_cur - series[-1 - k]["p"], 4) if (len(series) > k and series[-1 - k].get("p") is not None and p_cur is not None) else None
    chg_1d, chg_5d, chg_20d = (_chg(1), _chg(5), _chg(20)) if len(series) >= 60 else (
        round(p_cur - series[-2]["p"], 4) if (len(series) >= 2 and not last.get("anchor") and not series[-2].get("anchor")) else None, None, None)
    max_pt, min_pt = max(series, key=lambda x: x["p"]), min(series, key=lambda x: x["p"])
    return {
        "date": last["d"], "pen_pct": round(p_cur, 4), "chg_1d_pp": chg_1d, "chg_5d_pp": chg_5d, "chg_20d_pp": chg_20d,
        "pen_sh_pct": round(last["p_sh"], 4) if last.get("p_sh") is not None else None,
        "pen_alt_pct": round(last["p_alt"], 4) if last.get("p_alt") is not None else None,
        "aum_yi": round(last["aum"], 2), "sh_aum_yi": round(latest_sh_aum, 2), "sz_aum_yi": round(latest_sz_aum, 2),
        "denom_yi": round(latest_denom, 2), "index_close": round(last["idx"], 2) if last.get("idx") is not None else None,
        "max_3y": {"val": round(max_pt["p"], 4), "date": max_pt["d"]}, "min_3y": {"val": round(min_pt["p"], 4), "date": min_pt["d"]},
        "pctile_3y": round(sum(1 for v in p_vals if v <= p_cur) / len(p_vals) * 100.0, 1) if p_vals else 0.0,
    }

def _calc_day_flow(d: str, dp: str | None, sh_codes: list[str], sz_codes: list[str], sse_sh: dict[str, dict[str, float]], szse_sh: dict[str, dict[str, float]], prices: dict[str, dict[str, dict[str, float]]], split_m: dict[tuple[str, str], float], sz_split: dict[tuple[str, str], float], aum: float, prev_aum: float | None, idx_c: float | None, prev_idx: float | None) -> float | None:
    if not dp: return None
    has_split = any((c, d) in split_m for c in sh_codes) or any((c, d) in sz_split for c in sz_codes)
    if not has_split and (not sh_codes or (d in sse_sh and dp in sse_sh)) and (not sz_codes or (d in szse_sh and dp in szse_sh)):
        sh_c, sh_p, sz_c, sz_p = sse_sh.get(d) or {}, sse_sh.get(dp) or {}, szse_sh.get(d) or {}, szse_sh.get(dp) or {}
        flow = sum((sh_c[c] - sh_p[c]) * p["close"] for c in sh_codes if c in sh_c and c in sh_p and (p := (prices.get(f"sh{c}") or {}).get(d)))
        flow += sum((sz_c[c] - sz_p[c]) * p["close"] for c in sz_codes if c in sz_c and c in sz_p and (p := (prices.get(f"sz{c}") or {}).get(d)))
        return round(flow, 2)
    return round(aum - prev_aum * (idx_c / prev_idx), 2) if (prev_aum is not None and idx_c and prev_idx and prev_idx > 0) else None

def _build_index_daily_mv(
    idx_cfg: dict[str, Any], all_dates: list[str], calc_dates: list[str], sse_shares: dict[str, dict[str, float]],
    szse_official: dict[str, dict[str, float]], prices: dict[str, dict[str, dict[str, float]]], gmbd: dict[str, list[dict[str, Any]]],
    split_mults: dict[tuple[str, str], float], sz_split_mults: dict[tuple[str, str], float] | None = None,
) -> dict[str, Any]:
    sz_split, grade, sh_codes, sz_codes = sz_split_mults or {}, idx_cfg["precision_grade"], idx_cfg["sh_etfs"], idx_cfg["sz_etfs"]
    tdx_code, div_ff, div_adj = idx_cfg.get("tdx_code"), idx_cfg.get("div_ff"), idx_cfg.get("div_adj")
    sh_mv_daily = {d: sum((sse_shares.get(d) or {}).get(c, 0.0) * p["close"] * split_mults.get((c, d), 1.0)
                          for c in sh_codes if (sse_shares.get(d) or {}).get(c, 0.0) > 0 and (p := (prices.get(f"sh{c}") or {}).get(d))) for d in all_dates}
    date_objs, sz_mv_daily, sz_anchor_dates, c_quarter_mv, calc_set = {d: dt.date.fromisoformat(d) for d in all_dates}, {d: 0.0 for d in calc_dates}, set(), {}, set(calc_dates)
    use_ratio = grade in ("A", "B") and bool(sh_codes)
    for c in sz_codes:
        p_map = prices.get(f"sz{c}") or {}
        first_px, pts, seen_t = min(p_map, default="2099-01-01"), [], set()
        for item in gmbd.get(c) or []:
            qd, sh_yi = item["date"], item.get("end_shares_yi")
            if not (t_anc := (Q3_2023_ANCHOR_DATE if qd == "2023-09-30" else _nearest_le_date(calc_dates, qd)) if (qd and sh_yi is not None and qd >= "2023-09-30") else None):
                continue
            px = (p_map.get(t_anc) or {}).get("close")
            if use_ratio:
                sh_base, sz_anc = sh_mv_daily.get(t_anc, 0.0), (float(sh_yi) * px if (px and px > 0) else (float(item["net_asset_yi"]) if item.get("net_asset_yi") else None))
                if t_anc in seen_t or (qd < first_px and qd != "2023-09-30") or (qd == "2023-09-30" and first_px > DEFAULT_START_DATE) or sh_base <= 0 or sz_anc is None:
                    continue
                seen_t.add(t_anc)
                sz_anchor_dates.add(t_anc)
                pts.append((dt.date.fromisoformat(t_anc), sz_anc / sh_base))
            else:
                if t_anc in calc_set and px and px > 0:
                    c_quarter_mv[t_anc] = c_quarter_mv.get(t_anc, 0.0) + float(sh_yi) * px
                    sz_anchor_dates.add(t_anc)
                pts.append((dt.date.fromisoformat(t_anc), float(sh_yi)))
        for off_d in sorted(szse_official):
            if c in szse_official[off_d]:
                px = (p_map.get(off_d) or {}).get("close")
                if not use_ratio:
                    pts.append((dt.date.fromisoformat(off_d), szse_official[off_d][c]))
                elif sh_mv_daily.get(off_d, 0.0) > 0 and px and px > 0:
                    pts.append((dt.date.fromisoformat(off_d), szse_official[off_d][c] * px / sh_mv_daily[off_d]))
        pts.sort(key=lambda x: x[0])
        for d in calc_dates:
            if d >= first_px and (p_rec := p_map.get(d)):
                if d in szse_official and c in szse_official[d]:
                    sz_mv_daily[d] += szse_official[d][c] * p_rec["close"] * sz_split.get((c, d), 1.0)
                elif pts:
                    val = _interp_date_pts(pts, date_objs[d])
                    sz_mv_daily[d] += (sh_mv_daily.get(d, 0.0) * val) if use_ratio else (val * p_rec["close"])
    total_mv_daily = {d: sh_mv_daily.get(d, 0.0) + sz_mv_daily.get(d, 0.0) for d in calc_dates}
    series, idx_prices = [], (prices.get(tdx_code) or {}) if tdx_code else {}
    if div_ff and tdx_code:
        has_alt = bool(div_adj and abs(float(div_adj) - float(div_ff)) > 1e-6)
        for d in (sorted(set(c_quarter_mv) | (set(szse_official) & calc_set)) if grade == "C" else calc_dates):
            if not (idx_rec := idx_prices.get(d)) or idx_rec["close"] <= 0:
                continue
            idx_c, denom_ff, is_off = idx_rec["close"], idx_rec["close"] * div_ff, d in szse_official
            if grade == "C":
                aum, src, is_anc, p_sh_val, p_alt_val = (sz_mv_daily[d] if is_off else c_quarter_mv[d]), ("official_szse" if is_off else "quarterly_anchor"), (not is_off), None, None
            else:
                sh_mv, aum = sh_mv_daily.get(d, 0.0), total_mv_daily[d]
                p_alt_val, p_sh_val = (round(aum / (idx_c * div_adj) * 100.0, 4) if has_alt else None), (None if not sh_codes else round(sh_mv / denom_ff * 100.0, 4))
                src, is_anc = ((("official_szse" if is_off else "quarterly_anchor"), not is_off) if not sh_codes else
                               (("official_sse" if not sz_codes else ("dual_official" if is_off else "sse_plus_sz_mv_ratio")), False) if grade == "A" else
                               (("dual_official" if is_off else ("quarterly_anchor" if d in sz_anchor_dates else "sse_plus_sz_mv_ratio")), d in sz_anchor_dates))
            prv = series[-1] if series else None
            fl = None if (is_anc or not prv or prv.get("anchor")) else _calc_day_flow(d, prv["d"], sh_codes, sz_codes, sse_shares, szse_official, prices, split_mults, sz_split, aum, prv["aum"], idx_c, prv["idx"])
            series.append({"d": d, "p": round(aum / denom_ff * 100.0, 4), "p_sh": p_sh_val, "p_alt": p_alt_val, "aum": round(aum, 2), "idx": round(idx_c, 2), "flow": fl, "src": src, "anchor": is_anc})
    return {"sh_mv_daily": sh_mv_daily, "sz_mv_daily": sz_mv_daily, "total_mv_daily": total_mv_daily, "series": series}

def _build_top_etfs(idx_cfgs: list[dict[str, Any]], last_date: str, prev_date: str | None, sse_shares: dict[str, dict[str, float]], szse_official: dict[str, dict[str, float]], prices: dict[str, dict[str, dict[str, float]]], limit: int = 12) -> list[dict[str, Any]]:
    rows, seen = [], set()
    sh_cur, sh_prv = sse_shares.get(last_date) or {}, (sse_shares.get(prev_date) or {}) if prev_date else {}
    sz_cur, sz_prv = szse_official.get(last_date) or {}, (szse_official.get(prev_date) or {}) if prev_date else {}
    for cfg in idx_cfgs:
        names, hnotes = cfg.get("etf_names") or {}, cfg.get("huijin_etf_notes") or {}
        for ex, codes, cur_map, prv_map in (("SH", cfg["sh_etfs"], sh_cur, sh_prv), ("SZ", cfg["sz_etfs"], sz_cur, sz_prv)):
            for c in codes:
                if c not in seen:
                    seen.add(c)
                    px, sh_yi = ((prices.get(f"{ex.lower()}{c}") or {}).get(last_date) or {}).get("close"), cur_map.get(c)
                    if px is not None and sh_yi is not None:
                        prv_sh = prv_map.get(c)
                        rows.append({"code": c, "name": names.get(c, c), "ex": ex, "index_name": cfg["name"], "aum_yi": round(sh_yi * px, 2), "shares_yi": round(sh_yi, 3),
                                     "chg_1d_yi": round((sh_yi - prv_sh) * px, 2) if prv_sh is not None else None, "close": round(px, 3), "huijin_note": hnotes.get(c, "")})
    return sorted(rows, key=lambda r: r["aum_yi"], reverse=True)[:limit]

def _build_sentinel(registry: dict[str, Any], last_date: str, prev_date: str | None, date_5d_ago: str | None, sse_shares: dict[str, dict[str, float]], szse_official: dict[str, dict[str, float]], prices: dict[str, dict[str, dict[str, float]]], watch_results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    core_sec_codes = {c for idx in registry["indices"] if idx.get("include_in_all_a") for c in (idx["sh_etfs"] + idx["sz_etfs"])}
    watch_indices, anomalies = [], []
    for idx in registry["indices"]:
        res = watch_results.get(idx["id"]) or {}
        if idx.get("tier") == "watch" and (ser := res.get("series")):
            sh_tot, tot = (res.get("sh_mv_daily") or {}).get(last_date, 0.0), (res.get("total_mv_daily") or {}).get(last_date, 0.0)
            latest = _compute_latest_summary(ser, sh_tot, (res.get("sz_mv_daily") or {}).get(last_date, 0.0), (ser[-1]["idx"] * idx["div_ff"]) if (ser[-1].get("idx") and idx.get("div_ff")) else 0.0)
            watch_indices.append({**{k: idx[k] for k in ("id", "name", "short_name", "precision_grade")}, **{k: latest.get(k) for k in ("aum_yi", "pen_pct", "chg_1d_pp", "chg_5d_pp")},
                                  "etf_count": len(idx["sh_etfs"]) + len(idx["sz_etfs"]), "sh_share_pct": round(sh_tot / tot * 100.0, 1) if tot > 0 else 0.0, "note": (idx.get("huijin_anchor") or {}).get("note", "")})
    if isinstance(snap := read_json(ETF_SNAPSHOT_PATH), dict):
        sh_cur, sh_prv, sh_5d = sse_shares.get(last_date) or {}, (sse_shares.get(prev_date) or {}) if prev_date else {}, (sse_shares.get(date_5d_ago) or {}) if date_5d_ago else {}
        sz_cur, sz_prv = szse_official.get(last_date) or {}, (szse_official.get(prev_date) or {}) if prev_date else {}
        for r in snap.get("rows") or []:
            full_code = str(r.get("code") or "")
            if r.get("cat") != "宽基" or len(full_code) != 8:
                continue
            ex, code, px = full_code[:2].upper(), full_code[2:], float(r.get("close") or 0.0)
            cur_sh, prv_sh, d5_sh = (sh_cur.get(code), sh_prv.get(code), sh_5d.get(code)) if ex == "SH" else (sz_cur.get(code), sz_prv.get(code), None)
            if code in core_sec_codes or px <= 0 or cur_sh is None or cur_sh <= 0:
                continue
            chg_1d_sh = round(cur_sh - prv_sh, 3) if prv_sh is not None else None
            chg_1d_yi, chg_5d_yi = (round(chg_1d_sh * px, 2) if chg_1d_sh is not None else None), (round((cur_sh - d5_sh) * px, 2) if d5_sh is not None else None)
            vol_ratio, tail30, amt_yi = r.get("ratio"), r.get("tail30_ratio"), float(r.get("amount") or 0.0) / 1e8
            reasons = [msg for cond, msg in (
                (chg_1d_sh is not None and chg_1d_sh >= 5.0, f"单日净申购+{chg_1d_sh:.2f}亿份" if chg_1d_sh is not None else ""),
                (chg_1d_yi is not None and chg_1d_yi >= 15.0, f"单日净流入+{chg_1d_yi:.1f}亿" if chg_1d_yi is not None else ""),
                (chg_5d_yi is not None and chg_5d_yi >= 15.0, f"5日净流入+{chg_5d_yi:.1f}亿" if chg_5d_yi is not None else ""),
                (vol_ratio is not None and float(vol_ratio) >= 2.0 and amt_yi >= 1.5 and (chg_1d_yi is None or chg_1d_yi >= 0), f"放量{float(vol_ratio):.1f}倍" if vol_ratio is not None else ""),
            ) if cond]
            if reasons:
                anomalies.append({"code": code, "name": r.get("name") or code, "ex": ex, "aum_yi": round(cur_sh * px, 2), "shares_yi": round(cur_sh, 3),
                                  "chg_1d_shares_yi": chg_1d_sh, "chg_1d_yi": chg_1d_yi, "chg_5d_yi": chg_5d_yi,
                                  "vol_ratio": round(float(vol_ratio), 2) if vol_ratio is not None else None,
                                  "tail30_ratio": round(float(tail30), 3) if tail30 is not None else None, "reasons": reasons})
        anomalies = sorted(anomalies, key=lambda x: (abs(x["chg_1d_yi"] or 0.0), abs(x["chg_5d_yi"] or 0.0), x["aum_yi"]), reverse=True)[:15]
    return {"as_of": last_date, "watch_indices": watch_indices, "anomalies": anomalies, "excluded_indices": registry.get("excluded_indices") or [], "governance_notes": registry.get("governance_notes") or []}

def _build_volume_baselines(registry: dict[str, Any], calc_dates: list[str], prices: dict[str, dict[str, dict[str, float]]], window: int = 20) -> dict[str, Any]:
    recent, out_indices = calc_dates[-window:], []
    for cfg in (c for c in registry["indices"] if c.get("tier") in ("core", "watch")):
        names, hnotes, etf_rows, tot_avg20 = cfg.get("etf_names") or {}, cfg.get("huijin_etf_notes") or {}, [], 0.0
        for ex, codes in (("SH", cfg["sh_etfs"]), ("SZ", cfg["sz_etfs"])):
            for c in codes:
                p_map = prices.get(f"{ex.lower()}{c}") or {}
                if amts := [float(p_map[d]["amount"]) / 1e8 for d in recent if d in p_map and p_map[d].get("amount") and float(p_map[d]["amount"]) > 0]:
                    avg20_yi = sum(amts) / len(amts)
                    tot_avg20 += avg20_yi
                    if avg20_yi >= 0.3:
                        etf_rows.append({"code": c, "ts_code": f"{c}.{ex}", "name": names.get(c, c), "avg20_yi": round(avg20_yi, 2), "huijin_core": c in hnotes})
        out_indices.append({"id": cfg["id"], "short_name": cfg.get("short_name") or cfg["name"], "tier": cfg.get("tier"), "avg20_yi": round(tot_avg20, 2), "etfs": sorted(etf_rows, key=lambda r: r["avg20_yi"], reverse=True)[:6]})
    return {"as_of": recent[-1] if recent else "", "window_days": len(recent), "indices": out_indices}

def _make_index_entry(meta: dict[str, Any], sh_cnt: int, sz_cnt: int, sh_last: float, sz_last: float, denom_last: float, alt_label: str | None, series: list[dict[str, Any]], top_etfs: list[dict[str, Any]], style_breakdown: list[dict[str, Any]] | None = None, l2_proxy: dict[str, Any] | None = None) -> dict[str, Any]:
    tot = sh_last + sz_last
    return {**{k: meta[k] for k in ("id", "name", "short_name", "index_code", "precision_grade", "precision_note")},
            "div_ff": meta.get("div_ff"), "div_adj": meta.get("div_adj"), "etf_count": sh_cnt + sz_cnt, "sh_count": sh_cnt, "sz_count": sz_cnt,
            "sh_share_pct": round(sh_last / tot * 100.0, 1) if tot > 0 else 0.0, "alt_label": alt_label,
            "latest": _compute_latest_summary(series, sh_last, sz_last, denom_last), "style_breakdown": style_breakdown, "series": series, "l2_proxy": l2_proxy, "top_etfs": top_etfs}

def build_artifact(start_date: str = DEFAULT_START_DATE, end_date: str | None = None, force_prices: bool = False) -> dict[str, Any]:
    registry = load_registry()
    prices = load_or_fetch_prices(registry, start_date="2023-09-20", end_date=end_date, force=force_prices)["symbols"]
    if not (calc_dates := [d for d in sorted(prices.get("sh000300", {})) if d >= start_date and (not end_date or d <= end_date)]):
        raise RuntimeError("eltdx sh000300 返回空交易日序列")
    ensure_sse_cache([Q3_2023_ANCHOR_DATE] + calc_dates, max_workers=5)
    sse_shares = load_sse_cache([Q3_2023_ANCHOR_DATE] + calc_dates)
    if not (calc_dates := [d for d in calc_dates if d in sse_shares]):
        raise RuntimeError("无可用上交所官方份额缓存日期")
    all_dates = [Q3_2023_ANCHOR_DATE] + calc_dates
    ensure_szse_cache(all_dates, max_workers=4)
    szse_official = load_szse_archives()
    last_date, prev_date, date_5d_ago = calc_dates[-1], (calc_dates[-2] if len(calc_dates) >= 2 else None), (calc_dates[-6] if len(calc_dates) >= 6 else None)
    ltsz_map, gmbd, l2_159915 = load_or_fetch_em_ltsz(), load_or_fetch_gmbd(registry), load_or_fetch_cah_l2_159915(calc_dates[0], last_date)
    split_mults = detect_split_day_price_mults(sorted({c for i in registry["indices"] for c in i["sh_etfs"]}), all_dates, sse_shares, prices, "sh")
    sz_split_mults = detect_split_day_price_mults(sorted({c for i in registry["indices"] for c in i["sz_etfs"]}), all_dates, szse_official, prices, "sz")
    for tag, m in (("SH", split_mults), ("SZ", sz_split_mults)):
        if m:
            log(f"[split-guard {tag}] detected {len(m)} split days: {list(m.items())[:6]}")
    idx_by_id = {cfg["id"]: cfg for cfg in registry["indices"]}
    idx_results = {cfg["id"]: _build_index_daily_mv(cfg, all_dates, calc_dates, sse_shares, szse_official, prices, gmbd, split_mults, sz_split_mults) for cfg in registry["indices"]}
    idx_880008, all_a_denom, last_ltsz, last_880008 = prices.get("sh880008") or {}, {}, None, None
    for d in calc_dates:
        c8 = (idx_880008.get(d) or {}).get("close")
        if d in ltsz_map and ltsz_map[d] > 0:
            ltsz_val, last_880008 = (last_ltsz := ltsz_map[d]), (c8 if (c8 and c8 > 0) else last_880008)
        else:
            ltsz_val = last_ltsz * (c8 / last_880008) if (last_ltsz and last_880008 and c8 and c8 > 0) else (last_ltsz or 880000.0)
        all_a_denom[d] = ltsz_val * ALL_A_FF_RATIO
    core_sec_cfgs, watch_cfgs = [c for c in registry["indices"] if c.get("include_in_all_a")], [c for c in registry["indices"] if c.get("tier") == "watch"]
    all_a_sh_codes = [c for cfg in core_sec_cfgs for c in cfg["sh_etfs"]]
    all_a_sz_codes = [c for cfg in core_sec_cfgs for c in cfg["sz_etfs"]]
    all_a_codes = all_a_sh_codes + all_a_sz_codes
    assert len(all_a_codes) == len(set(all_a_codes)), "Duplicate ETF in all_a"
    all_a_series, all_a_sh_mv, all_a_sz_mv = [], {}, {}
    for d in calc_dates:
        sh_sum = sum(idx_results[c["id"]]["sh_mv_daily"].get(d, 0.0) for c in core_sec_cfgs)
        sz_sum = sum(idx_results[c["id"]]["sz_mv_daily"].get(d, 0.0) for c in core_sec_cfgs)
        tot_sum, watch_sum, denom, c8 = sh_sum + sz_sum, sum(idx_results[c["id"]]["total_mv_daily"].get(d, 0.0) for c in watch_cfgs), all_a_denom[d], (idx_880008.get(d) or {}).get("close")
        all_a_sh_mv[d], all_a_sz_mv[d] = sh_sum, sz_sum
        prv = all_a_series[-1] if all_a_series else None
        fl = _calc_day_flow(d, prv["d"], all_a_sh_codes, all_a_sz_codes, sse_shares, szse_official, prices, split_mults, sz_split_mults, tot_sum, prv["aum"], c8, prv["idx"]) if prv else None
        all_a_series.append({"d": d, "p": round(tot_sum / denom * 100.0, 4), "p_sh": round(sh_sum / denom * 100.0, 4), "p_alt": round((tot_sum + watch_sum) / denom * 100.0, 4), "aum": round(tot_sum, 2), "idx": round(c8, 2) if c8 else None, "flow": fl, "src": "dual_official" if d in szse_official else "sse_plus_sz_mv_ratio", "anchor": False})
    tot_last, _mv_sum = all_a_sh_mv[last_date] + all_a_sz_mv[last_date], (lambda cfgs, d: sum(idx_results[c["id"]]["total_mv_daily"].get(d, 0.0) for c in cfgs) if d else None)
    style_breakdown = [
        {"key": bk, "label": bl, "aum_yi": round(cur, 2), "share_pct": round(cur / tot_last * 100.0, 2) if tot_last > 0 else 0.0,
         "chg_1d_yi": round(cur - a1, 2) if a1 is not None else None, "chg_5d_yi": round(cur - a5, 2) if a5 is not None else None, "indices": [c["short_name"] for c in b_cfgs]}
        for bk, bl in STYLE_LABELS for b_cfgs in ([c for c in core_sec_cfgs if c.get("style_bucket") == bk],)
        for cur, a1, a5 in ((_mv_sum(b_cfgs, last_date) or 0.0, _mv_sum(b_cfgs, prev_date), _mv_sum(b_cfgs, date_5d_ago)),)
    ]
    order = list(registry["core_order"])
    all_a_meta = {"id": "all_a", "name": "全A龙队宽基", "short_name": "全A", "index_code": "880008.SH", "precision_grade": "A", "precision_note": "10大龙队宽基（6核心+4次级）场内ETF严格去重汇总（沪深双所官档全3年日频）÷ 全A自由流通市值(东财LTSZ×0.495)"}
    indices_out: dict[str, Any] = {"all_a": _make_index_entry(
        all_a_meta, sum(len(c["sh_etfs"]) for c in core_sec_cfgs), sum(len(c["sz_etfs"]) for c in core_sec_cfgs), all_a_sh_mv[last_date], all_a_sz_mv[last_date], all_a_denom[last_date],
        "含中证A500广义宽基", all_a_series, _build_top_etfs(core_sec_cfgs, last_date, prev_date, sse_shares, szse_official, prices, limit=15), style_breakdown=style_breakdown)}
    for idx_id in (i for i in order if i != "all_a"):
        cfg, res = idx_by_id[idx_id], idx_results[idx_id]
        idx_px = ((prices.get(cfg["tdx_code"]) or {}).get(last_date) or {}).get("close", 0.0)
        has_alt = bool(cfg.get("div_adj") and abs(float(cfg["div_adj"]) - float(cfg.get("div_ff") or 0.0)) >= 1e-6)
        alt_label = "成分复算分母(Z哥口径)" if idx_id == "000300.SH" else ("调整市值分母" if (cfg["precision_grade"] != "C" and has_alt) else None)
        indices_out[idx_id] = _make_index_entry(
            cfg, len(cfg["sh_etfs"]), len(cfg["sz_etfs"]), res["sh_mv_daily"].get(last_date, 0.0), res["sz_mv_daily"].get(last_date, 0.0),
            idx_px * cfg["div_ff"] if (idx_px and cfg.get("div_ff")) else 0.0, alt_label, res["series"],
            _build_top_etfs([cfg], last_date, prev_date, sse_shares, szse_official, prices, limit=12), l2_proxy=l2_159915 if idx_id == "399006.SZ" else None)
    artifact = {
        "ok": True, "available": True, "schema": 1, "order": order, "indices": indices_out,
        "meta": {"as_of": last_date, "generated_at": now_str(), "range_start": calc_dates[0], "range_end": last_date, "trading_days": len(calc_dates), "sim_replay": False, "watermark8": "",
                 "share_release_note": "沪深官方份额于交易日盘后约 21:45–22:50 放数，盘中及放数前展示最近官档日定格值", "registry_version": registry.get("registry_version", "1.0.0"),
                 "holdings_report_anchor": registry.get("holdings_report_anchor", ""), "next_audit_window": registry.get("next_audit_window", "")},
        "sentinel": _build_sentinel(registry, last_date, prev_date, date_5d_ago, sse_shares, szse_official, prices, idx_results),
        "volume_baselines": _build_volume_baselines(registry, calc_dates, prices, window=20),
        "live": {"available": False, "asof": "", "note": "收盘定格态（盘中由只读接口实时叠加龙头ETF行情）", "etfs": []},
    }
    write_json_atomic(OUT_PATH, artifact, compact=True)
    log(f"[DONE] wrote {OUT_PATH} ({OUT_PATH.stat().st_size / 1024.0:.1f} KB, as_of={last_date}, days={len(calc_dates)})")
    return artifact

def _find_prev_trade_day(target_iso: str, known_dates: list[str] | None = None) -> str | None:
    if known_dates and (prev := [d for d in known_dates if d < target_iso]): return prev[-1]
    if CACHE_SSE_DIR.is_dir() and (cached := sorted(p.stem for p in CACHE_SSE_DIR.glob("*.json") if p.stem < target_iso)): return cached[-1]
    d = dt.date.fromisoformat(target_iso)
    for _ in range(10):
        d -= dt.timedelta(days=1)
        if d.weekday() < 5: return d.isoformat()
    return None

def _standalone_build_dual_exchange(target_iso: str, known_dates: list[str] | None = None) -> dict[str, Any]:
    prev_iso = _find_prev_trade_day(target_iso, known_dates=known_dates)
    _st = lambda status, date=None, **kw: {"status": status, "date": date, "prev_date": prev_iso, **kw}
    sse_status, sse_raw_today = _st("not_released"), None
    try:
        raw_today = fetch_sse_day_raw(target_iso, max_retries=3)
        raw_prev: dict[str, float] = (prev_doc.get("tot_vol_wan") or {}) if (prev_iso and isinstance(prev_doc := read_json(CACHE_SSE_DIR / f"{prev_iso}.json"), dict)) else {}
        if prev_iso and not raw_prev:
            try:
                raw_prev = fetch_sse_day_raw(prev_iso, max_retries=2)
            except Exception:
                pass
        reasons = [f"{a} 缺值" for a in SSE_ANCHORS if raw_today.get(a) is None]
        if (present := [a for a in SSE_ANCHORS if raw_today.get(a) is not None]) and all(raw_prev.get(a) is not None and abs(float(raw_today[a]) - float(raw_prev[a])) < 1e-6 for a in present):
            reasons.append(f"锚点 {'/'.join(SSE_ANCHORS)} 全部与前一交易日相同（疑似 T-1 副本）")
        sse_status, sse_raw_today = (_st("stale_repeat", reason="；".join(reasons)), None) if reasons else (_st("ok", target_iso, count=len(raw_today)), raw_today)
    except Exception as exc:
        sse_status = _st("not_released" if "empty_rows" in str(exc) else "error", reason=str(exc))
    szse_status, existing_sz = _st("not_released"), load_szse_archives().get(target_iso)
    if existing_sz and len(existing_sz) >= SZSE_HIST_MIN_COUNT:
        szse_status = _st("ok", target_iso, count=len(existing_sz))
    else:
        hist_hit = False
        try:
            if (day_sh := fetch_szse_hist_range(target_iso, target_iso, max_retries=2).get(target_iso)) and len(day_sh) >= SZSE_HIST_MIN_COUNT:
                _save_szse_archive(target_iso, day_sh, CACHE_SZSE_DIR, source="szse.scsj_fund_jjgm")
                szse_status, hist_hit = _st("ok", target_iso, count=len(day_sh)), True
        except Exception:
            pass
        if not hist_hit:
            try:
                live_date, live_shares = fetch_szse_latest_standalone(archive_dir=CACHE_SZSE_DIR)
                szse_status = _st("ok", target_iso, count=len(live_shares)) if live_date == target_iso else _st("date_mismatch", live_date, reason=f"深交所官网最新日期为 {live_date} ≠ 目标日 {target_iso}，拒绝跨日采用")
            except Exception as exc:
                szse_status = _st("error", reason=str(exc))
    return {"date": target_iso, "prev_date": prev_iso, "exchange_status": {"sse": sse_status, "szse": szse_status}, "_sse_raw": sse_raw_today}

def _check_dual_exchange(target_iso: str, all_codes: tuple[str, ...], known_dates: list[str] | None = None) -> dict[str, Any]:
    if (eso_file := WS / "engine/collectors/etf_share_official.py").is_file():
        if str(eso_file.parent) not in sys.path:
            sys.path.insert(0, str(eso_file.parent))
        import etf_share_official as eso  # noqa: PLC0415
        return eso.build_dual_exchange(target_iso, all_codes, szse_archive_dir=str(SZSE_ARCHIVE_DIR), allow_live_szse=True)
    return _standalone_build_dual_exchange(target_iso, known_dates=known_dates)

def run_update_today(date_str: str | None = None, wait_retry: bool = False, retry_interval: int = 600, max_retries: int = 4) -> int:
    target_iso, registry = _norm_date_iso(date_str) if date_str else dt.date.today().isoformat(), load_registry()
    all_codes, prices_refreshed = tuple(sorted({c for idx in registry["indices"] for c in (idx["sh_etfs"] + idx["sz_etfs"])})), False
    if not OUT_PATH.is_file():
        log(f"[update-today] {OUT_PATH.name} 尚不存在，自动执行首跑初始化...")
        build_artifact(force_prices=True)
        prices_refreshed = True
    existing_as_of = str(((doc.get("meta") or {}).get("as_of") or "")) if isinstance(doc := read_json(OUT_PATH), dict) else ""
    hs300_dates = sorted((load_or_fetch_prices(registry, start_date="2023-09-20", force=not prices_refreshed).get("symbols") or {}).get("sh000300", {}))
    past_days = [d for d in hs300_dates if DEFAULT_START_DATE <= d < target_iso]
    missing_past = [d for d in past_days if ((existing_as_of and d > existing_as_of) or d in set(past_days[-10:])) and not (CACHE_SSE_DIR / f"{d}.json").is_file()]
    caught_up = False
    if missing_past:
        log(f"[update-today] 检测到缺失的近期沪市交易日 {missing_past}，自动补追上交所官档...")
        caught_up = ensure_sse_cache(missing_past, max_workers=5).get("fetched", 0) > 0
    total_attempts, last_sse_st, last_szse_st, last_sse_raw = ((max(0, int(max_retries)) + 1) if wait_retry else 1), {}, {}, None
    for attempt in range(total_attempts):
        log(f"[update-today] attempt {attempt + 1}/{total_attempts} checking dual-exchange official release for {target_iso} ({len(all_codes)} ETFs)...")
        rec = _check_dual_exchange(target_iso, all_codes, known_dates=hs300_dates)
        last_sse_st, last_szse_st, last_sse_raw = rec["exchange_status"]["sse"], rec["exchange_status"]["szse"], (rec.get("_sse_raw") or last_sse_raw)
        log(f"[update-today] SSE={last_sse_st.get('status')} ({last_sse_st.get('date')}), SZSE={last_szse_st.get('status')} ({last_szse_st.get('date')})")
        if last_sse_st.get("status") == "ok" and (last_szse_st.get("status") == "ok" or not wait_retry or attempt == total_attempts - 1):
            raw_sh = last_sse_raw or fetch_sse_day_raw(target_iso, max_retries=3)
            _write_sse_day(target_iso, raw_sh)
            log(f"[update-today] cached SSE {target_iso} ({len(raw_sh)} ETFs), rebuilding artifact...")
            build_artifact(force_prices=target_iso not in hs300_dates)
            return 0
        if attempt < total_attempts - 1:
            log(f"[update-today] {target_iso} 官档未齐（SSE={last_sse_st.get('status')}, SZSE={last_szse_st.get('status')}），{retry_interval}s 后第 {attempt + 2}/{total_attempts} 次重试...")
            time.sleep(max(1, int(retry_interval)))
    if caught_up:
        log("[update-today] 已补追缺失历史交易日，刷新产物（当日尚未放数不造假）...")
        build_artifact(force_prices=False)
    log(f"[update-today] pending_today: {target_iso} 交易所尚未放数（SSE={last_sse_st.get('reason', last_sse_st.get('status'))}, SZSE={last_szse_st.get('reason', last_szse_st.get('status'))}），如实保留旧官档不造假，退出 0。")
    return 0

def _fetch_cyrjg(code: str) -> dict[str, Any] | None:
    try:
        for tds in _em_table_rows(_EM_FUND_URL % ("cyrjg", code), 15):
            if len(tds) >= 5 and _DATE_ISO_RE.match(d := re.sub(r"<[^>]+>", "", tds[0]).strip()):
                return {"report_date": d, "inst_pct": _parse_float(tds[1]), "indiv_pct": _parse_float(tds[2]), "total_shares_yi": _parse_float(tds[4])}
    except Exception:
        return None
    return None

def run_audit_holdings() -> int:
    registry = load_registry()
    log(f"=== 龙队多指数注册表 · 定期报告机构持仓占比审计（只读，不自动改写注册表）===\n注册表版本: {registry.get('registry_version')} | 当前锚点: {registry.get('holdings_report_anchor')}\n下次审计窗口: {registry.get('next_audit_window')}\n")
    targets = [(idx["name"], c, (idx.get("etf_names") or {}).get(c, c)) for idx in registry["indices"] for c in (idx["sh_etfs"] + idx["sz_etfs"])[:2]]
    for idx_nm, c, nm, info in sorted(((*it, res if err is None else None) for it, res, err in _run_pool(lambda x: _fetch_cyrjg(x[1]), targets, 6)), key=lambda x: (x[0], x[1])):
        if info:
            inst, indiv = (f"{info['inst_pct']:.2f}%" if info["inst_pct"] is not None else "N/A"), (f"{info['indiv_pct']:.2f}%" if info["indiv_pct"] is not None else "N/A")
            log(f"  {idx_nm:10s} | {c} {nm:16s} | 报告期={info['report_date']} | 机构={inst:>7s} 个人={indiv:>7s}{' [高机构控盘]' if (info['inst_pct'] or 0) >= 60.0 else ''}")
        else:
            log(f"  {idx_nm:10s} | {c} {nm:16s} | 查询失败/暂无数据")
    log("\n审计完成（如需调整注册表，请人工核对定期报告前十大持有人后再修改 config/dragon_etf_registry.json）。")
    return 0

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="多指数龙队穿透率离线回补/日更/审计工具")
    for flag in ("--backfill", "--update-today", "--audit-holdings", "--wait-retry", "--force-prices"):
        ap.add_argument(flag, action="store_true")
    for flag, kw in (("--ws", {}), ("--data-dir", {}), ("--out-dir", {}), ("--date", {}), ("--end", {}),
                     ("--start", {"default": DEFAULT_START_DATE}), ("--retry-interval", {"type": int, "default": 600}), ("--max-retries", {"type": int, "default": 4})):
        ap.add_argument(flag, **kw)
    args = ap.parse_args(argv)
    configure_paths(ws_dir=args.ws, data_dir=args.data_dir, out_dir=args.out_dir)
    if args.audit_holdings: return run_audit_holdings()
    if args.update_today: return run_update_today(args.date, wait_retry=args.wait_retry, retry_interval=args.retry_interval, max_retries=args.max_retries)
    if args.backfill: build_artifact(start_date=args.start, end_date=args.end, force_prices=args.force_prices); return 0
    ap.print_help(); return 1

if __name__ == "__main__": raise SystemExit(main())
