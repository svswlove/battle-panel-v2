# -*- coding: utf-8 -*-
r"""dragon_penetration_build.py · 多指数龙队穿透率离线回补 / 日更 / 持仓审计工具。"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import io
import json
import math
import os
import re
import shutil
import ssl
import struct
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_SCRIPT_PATH = Path(__file__).resolve()
PANEL_V2 = _SCRIPT_PATH.parents[1]
REGISTRY_PATH = PANEL_V2 / "config" / "dragon_etf_registry.json"

WS = PANEL_V2
DATA_DIR = PANEL_V2 / "data"
OUT_DIR = DATA_DIR / "panel_v2" / "intraday"
OUT_PATH = OUT_DIR / "dragon_penetration_latest.json"
CACHE_DIR = OUT_DIR / "penetration_cache"
CACHE_SSE_DIR = CACHE_DIR / "sse"
CACHE_SZSE_DIR = CACHE_DIR / "szse"
CACHE_PRICES_PATH = CACHE_DIR / "prices_eltdx.json"
CACHE_LTSZ_PATH = CACHE_DIR / "em_rzrq_ltsz.json"
CACHE_GMBD_PATH = CACHE_DIR / "em_gmbd.json"
CACHE_L2_PATH = CACHE_DIR / "cah_l2_159915.json"
PHASE1_SSE_CACHE = WS / "OH-Works" / "临时文件" / "_inbox" / "20261215_hs300_penetration" / "model" / "cache_sse"
SZSE_ARCHIVE_DIR = DATA_DIR / "panel" / "etf_share_szse"
ETF_SNAPSHOT_PATH = DATA_DIR / "panel" / "etf_snapshot_latest.json"

def _default_ws_root() -> Path:
    env_ws = os.environ.get("PANEL_V2_WS", "").strip()
    if env_ws:
        return Path(env_ws).expanduser().resolve()
    parents = _SCRIPT_PATH.parents
    return parents[3] if (len(parents) >= 4 and parents[2].name == "projects") else PANEL_V2

def configure_paths(ws_dir: Optional[str | Path] = None, data_dir: Optional[str | Path] = None, out_dir: Optional[str | Path] = None) -> None:
    """按 命令行 > 环境变量 > 自动推导配置全部路径。"""
    global WS, DATA_DIR, OUT_DIR, OUT_PATH, CACHE_DIR, CACHE_SSE_DIR, CACHE_SZSE_DIR
    global CACHE_PRICES_PATH, CACHE_LTSZ_PATH, CACHE_GMBD_PATH, CACHE_L2_PATH
    global PHASE1_SSE_CACHE, SZSE_ARCHIVE_DIR, ETF_SNAPSHOT_PATH
    WS = Path(ws_dir).expanduser().resolve() if ws_dir else _default_ws_root()
    env_data, env_out = os.environ.get("PANEL_V2_DATA_DIR", "").strip(), os.environ.get("PANEL_V2_OUT_DIR", "").strip()
    DATA_DIR = Path(data_dir).expanduser().resolve() if data_dir else (Path(env_data).expanduser().resolve() if env_data else WS / "data")
    if out_dir:
        OUT_DIR = Path(out_dir).expanduser().resolve()
    elif data_dir or not env_out:
        OUT_DIR = DATA_DIR / "panel_v2" / "intraday"
    else:
        p = Path(env_out).expanduser().resolve()
        OUT_DIR = p if p.name == "intraday" else (p / "intraday")
    OUT_PATH = OUT_DIR / "dragon_penetration_latest.json"
    CACHE_DIR = OUT_DIR / "penetration_cache"
    CACHE_SSE_DIR, CACHE_SZSE_DIR = CACHE_DIR / "sse", CACHE_DIR / "szse"
    CACHE_PRICES_PATH, CACHE_LTSZ_PATH = CACHE_DIR / "prices_eltdx.json", CACHE_DIR / "em_rzrq_ltsz.json"
    CACHE_GMBD_PATH, CACHE_L2_PATH = CACHE_DIR / "em_gmbd.json", CACHE_DIR / "cah_l2_159915.json"
    PHASE1_SSE_CACHE = WS / "OH-Works" / "临时文件" / "_inbox" / "20261215_hs300_penetration" / "model" / "cache_sse"
    SZSE_ARCHIVE_DIR = DATA_DIR / "panel" / "etf_share_szse"
    ETF_SNAPSHOT_PATH = DATA_DIR / "panel" / "etf_snapshot_latest.json"

configure_paths()

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
SSE_URL = "https://query.sse.com.cn/commonQuery.do?sqlId=COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L&STAT_DATE=%s&pageHelp.pageSize=2000&pageHelp.pageNo=1&pageHelp.beginPage=1&pageHelp.endPage=1"
SSE_HDR = {"User-Agent": _UA, "Referer": "https://www.sse.com.cn/"}
SSE_ANCHORS = ("510300", "510050")
SZSE_META_URL = "https://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=1945&TABKEY=tab1&PAGENO=1"
SZSE_XLSX_URL = "https://www.szse.cn/api/report/ShowReport?SHOWTYPE=xlsx&CATALOGID=1945&TABKEY=tab1"
SZSE_HIST_XLSX_URL = "https://www.szse.cn/api/report/ShowReport?SHOWTYPE=xlsx&CATALOGID=scsj_fund_jjgm&TABKEY=tab1&txtStart=%s&txtEnd=%s&jjlb=ETF"
SZSE_HDR = {"User-Agent": _UA, "Referer": "https://www.szse.cn/market/product/list/etfList/index.html"}
SZSE_MIN_COUNT, SZSE_HIST_MIN_COUNT = 500, 100
_DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EM_HDR = {"User-Agent": _UA, "Referer": "https://fundf10.eastmoney.com/"}
EM_DATA_HDR = {"User-Agent": _UA, "Referer": "https://data.eastmoney.com/rzrq/"}

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=_CTX))

Q3_2023_ANCHOR_DATE = "2023-09-28"
DEFAULT_START_DATE = "2023-12-01"
ALL_A_FF_RATIO = 0.495
STYLE_LABELS = (("large", "大盘蓝筹"), ("mid", "中盘平衡"), ("small", "小盘流动性"), ("tech", "双创硬科技"))

def _atomic_write_json(path: Path, data: Any, indent: Optional[int] = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":") if indent is None else None, indent=indent), encoding="utf-8")
    os.replace(tmp, path)

def _http_get(url: str, headers: Dict[str, str], timeout: int = 25) -> bytes:
    with _NO_PROXY_OPENER.open(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
        return resp.read()

def _retry(fn, attempts: int, err_prefix: str, backoff=lambda i: min(10.0, 2.0**i)):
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

def load_registry() -> Dict[str, Any]:
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))

def _nearest_le_date(dates: List[str], target: str) -> Optional[str]:
    res = None
    for d in dates:
        if d <= target:
            res = d
        else:
            break
    return res

def _parse_float(s: str) -> Optional[float]:
    s = re.sub(r"<[^>]+>", "", str(s or "")).replace(",", "").replace("%", "").strip()
    if not s or s in ("---", "--", "-"):
        return None
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None

def _interp_date_pts(pts: List[Tuple[dt.date, float]], cur_dt: dt.date) -> float:
    if cur_dt <= pts[0][0]:
        return pts[0][1]
    if cur_dt >= pts[-1][0]:
        return pts[-1][1]
    for k in range(len(pts) - 1):
        d0, v0 = pts[k]
        d1, v1 = pts[k + 1]
        if d0 <= cur_dt <= d1:
            span = (d1 - d0).days
            return v0 + ((cur_dt - d0).days / span if span > 0 else 0.0) * (v1 - v0)
    return pts[-1][1]

def _write_sse_day(date_iso: str, data: Dict[str, float]) -> None:
    _atomic_write_json(CACHE_SSE_DIR / f"{date_iso}.json", {
        "date": date_iso, "source": "sse.commonQuery",
        "unit": "万份 (TOT_VOL, ÷1e4=亿份)", "count": len(data), "tot_vol_wan": data,
    })

# 1. 上交所缓存导入与补拉
def import_phase1_sse_cache() -> int:
    CACHE_SSE_DIR.mkdir(parents=True, exist_ok=True)
    if not PHASE1_SSE_CACHE.is_dir():
        return 0
    copied = 0
    for src in PHASE1_SSE_CACHE.glob("*.json"):
        dst = CACHE_SSE_DIR / src.name
        if not dst.is_file() or dst.stat().st_size < 100:
            shutil.copy2(src, dst)
            copied += 1
    return copied

def fetch_sse_day_raw(date_iso: str, max_retries: int = 4) -> Dict[str, float]:
    """拉取单日上交所全部 ETF 官方份额（TOT_VOL 单位=万份）。"""
    def _once():
        js = json.loads(_http_get(SSE_URL % date_iso, SSE_HDR, 25).decode("utf-8", "ignore"))
        out = {}
        for r in (js.get("pageHelp") or {}).get("data") or js.get("result") or []:
            if code := str(r.get("SEC_CODE") or "").strip():
                try:
                    out[code] = float(r["TOT_VOL"])
                except Exception:
                    pass
        return (True, out) if out else (False, "empty_rows")
    return _retry(_once, max_retries, f"SSE fetch failed {date_iso}: ")

def ensure_sse_cache(dates: List[str], max_workers: int = 5) -> Dict[str, Any]:
    imported = import_phase1_sse_cache()
    todo = [d for d in dates if not ((CACHE_SSE_DIR / f"{d}.json").is_file() and (CACHE_SSE_DIR / f"{d}.json").stat().st_size > 100)]
    cached = len(dates) - len(todo)
    print(f"[SSE] total={len(dates)}, imported={imported}, cached={cached}, todo={len(todo)}", flush=True)
    if not todo:
        return {"total": len(dates), "cached": cached, "fetched": 0, "failed": []}
    def _worker(d_iso: str) -> Tuple[str, bool, str]:
        try:
            data = fetch_sse_day_raw(d_iso, max_retries=4)
            _write_sse_day(d_iso, data)
            return d_iso, True, str(len(data))
        except Exception as exc:
            return d_iso, False, str(exc)
    fetched, failed = 0, []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        for fut in concurrent.futures.as_completed([pool.submit(_worker, d) for d in todo]):
            d, ok, info = fut.result()
            if ok:
                fetched += 1
            else:
                failed.append(d)
                print(f"[SSE] FAIL {d}: {info}", flush=True)
    return {"total": len(dates), "cached": cached, "fetched": fetched, "failed": sorted(failed)}

def load_sse_cache(dates: List[str]) -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    for d in dates:
        p = CACHE_SSE_DIR / f"{d}.json"
        if p.is_file():
            try:
                tv = json.loads(p.read_text(encoding="utf-8")).get("tot_vol_wan") or {}
                out[d] = {str(c): float(v) / 1e4 for c, v in tv.items()}
            except Exception:
                pass
    return out

# 2. 深交所不可变日归档读取与官方 xlsx 解析
def load_szse_archives() -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    for arch_dir in (SZSE_ARCHIVE_DIR, CACHE_SZSE_DIR):
        if not arch_dir.is_dir():
            continue
        for p in sorted(arch_dir.glob("*.json")):
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
                d, shares = doc.get("date"), doc.get("shares_yi")
                if d and isinstance(shares, dict):
                    out[d] = {str(k): float(v) for k, v in shares.items()}
            except Exception:
                pass
    return out

def _norm_date_iso(raw: str) -> str:
    s = str(raw or "").strip()
    if len(s) == 8 and s.isdigit():
        s = f"{s[:4]}-{s[4:6]}-{s[6:]}"
    if not _DATE_ISO_RE.match(s):
        raise ValueError(f"非法日期格式: {raw!r}（需要 YYYY-MM-DD 或 YYYYMMDD）")
    dt.date.fromisoformat(s)
    return s

def _col_index_from_ref(ref: str) -> int:
    idx = 0
    for ch in ref:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return max(0, idx - 1)

def _read_xlsx_rows(xlsx_bytes: bytes, label: str = "深交所 xlsx") -> List[Dict[int, str]]:
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as zf:
        names = zf.namelist()
        shared = (
            ["".join(t.text or "" for t in si.findall(".//m:t", ns)) for si in ET.fromstring(zf.read("xl/sharedStrings.xml")).findall("m:si", ns)]
            if "xl/sharedStrings.xml" in names else []
        )
        sheet = "xl/worksheets/sheet1.xml"
        if sheet not in names:
            cands = sorted(n for n in names if n.startswith("xl/worksheets/sheet"))
            if not cands:
                raise RuntimeError(f"{label} 缺少 worksheet")
            sheet = cands[0]
        root = ET.fromstring(zf.read(sheet))
    rows: List[Dict[int, str]] = []
    for row_el in root.findall(".//m:sheetData/m:row", ns):
        cells: Dict[int, str] = {}
        for pos, c_el in enumerate(row_el.findall("m:c", ns)):
            ref = c_el.attrib.get("r") or ""
            ci = _col_index_from_ref(ref) if ref else pos
            ctype = c_el.attrib.get("t", "")
            if ctype == "inlineStr":
                val = "".join(t.text or "" for t in c_el.findall(".//m:t", ns))
            else:
                v_el = c_el.find("m:v", ns)
                txt = v_el.text if (v_el is not None and v_el.text is not None) else ""
                if ctype == "s" and txt:
                    idx = int(txt)
                    val = shared[idx] if 0 <= idx < len(shared) else ""
                else:
                    val = txt
            cells[ci] = val.strip()
        if cells:
            rows.append(cells)
    return rows

def _parse_szse_xlsx(xlsx_bytes: bytes) -> Dict[str, float]:
    rows = _read_xlsx_rows(xlsx_bytes, "深交所 xlsx")
    if not rows:
        raise RuntimeError("深交所 xlsx 内容为空")
    hdr = rows[0]
    code_col = next((i for i, v in hdr.items() if "代码" in v), 0)
    vol_col = next((i for i, v in hdr.items() if "规模" in v or "份" in v), 3)
    out: Dict[str, float] = {}
    for row in rows[1:]:
        code, raw_vol = row.get(code_col, "").strip(), row.get(vol_col, "").replace(",", "").strip()
        if len(code) == 6 and code.isdigit() and raw_vol:
            try:
                out[code] = float(raw_vol) / 1e8
            except ValueError:
                pass
    return out

def _save_szse_archive(official_date: str, shares_yi: Dict[str, float], archive_dir: Path, source: str = "szse.CATALOGID=1945") -> Path:
    archive_dir.mkdir(parents=True, exist_ok=True)
    path = archive_dir / f"{official_date.replace('-', '')}.json"
    _atomic_write_json(path, {
        "date": official_date, "source": source, "unit": "亿份", "count": len(shares_yi),
        "fetched_at": dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "shares_yi": {k: round(v, 4) for k, v in sorted(shares_yi.items())},
    }, indent=1)
    return path

def _parse_szse_hist_xlsx(xlsx_bytes: bytes) -> Dict[str, Dict[str, float]]:
    rows = _read_xlsx_rows(xlsx_bytes, "深交所 scsj_fund_jjgm xlsx")
    if len(rows) < 2:
        return {}
    hdr = rows[0]
    date_col = next((i for i, v in hdr.items() if "日期" in v), 0)
    code_col = next((i for i, v in hdr.items() if "代码" in v), 1)
    vol_col = next((i for i, v in hdr.items() if "规模" in v or "份" in v), 3)
    divisor = 1e4 if "万份" in str(hdr.get(vol_col, "")) else 1e8
    by_date: Dict[str, Dict[str, float]] = {}
    for row in rows[1:]:
        d_raw, code = row.get(date_col, "").strip(), row.get(code_col, "").strip()
        raw_vol = row.get(vol_col, "").replace(",", "").strip()
        if _DATE_ISO_RE.match(d_raw) and len(code) == 6 and code.isdigit() and raw_vol:
            try:
                v = float(raw_vol) / divisor
                if v >= 0:
                    by_date.setdefault(d_raw, {})[code] = v
            except ValueError:
                pass
    return by_date

def fetch_szse_hist_range(start_iso: str, end_iso: str, max_retries: int = 3) -> Dict[str, Dict[str, float]]:
    url = SZSE_HIST_XLSX_URL % (start_iso, end_iso)
    def _once():
        raw = _http_get(url, SZSE_HDR, 30)
        return (True, _parse_szse_hist_xlsx(raw)) if (len(raw) > 200 and raw[:2] == b"PK") else (False, f"non_xlsx_len={len(raw)}")
    return _retry(_once, max_retries, f"SZSE scsj_fund_jjgm fetch failed {start_iso}..{end_iso}: ", lambda i: min(8.0, 2.0**i))

def _half_month_chunks(dates: List[str]) -> List[Tuple[str, str]]:
    chunks: Dict[Tuple[int, int, int], Tuple[str, str]] = {}
    for d in sorted(set(dates)):
        o = dt.date.fromisoformat(d)
        half = 0 if o.day <= 15 else 1
        key = (o.year, o.month, half)
        if key not in chunks:
            if half == 0:
                chunks[key] = (dt.date(o.year, o.month, 1).isoformat(), dt.date(o.year, o.month, 15).isoformat())
            else:
                nxt = dt.date(o.year + 1, 1, 1) if o.month == 12 else dt.date(o.year, o.month + 1, 1)
                chunks[key] = (dt.date(o.year, o.month, 16).isoformat(), (nxt - dt.timedelta(days=1)).isoformat())
    return [chunks[k] for k in sorted(chunks)]

def ensure_szse_cache(dates: List[str], max_workers: int = 4) -> Dict[str, Any]:
    CACHE_SZSE_DIR.mkdir(parents=True, exist_ok=True)
    todo, cached = [], 0
    for d in dates:
        p = CACHE_SZSE_DIR / f"{d.replace('-', '')}.json"
        ok_cached = False
        if p.is_file() and p.stat().st_size > 200:
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
                ok_cached = doc.get("source") == "szse.scsj_fund_jjgm" and int(doc.get("count") or 0) >= SZSE_HIST_MIN_COUNT
            except Exception:
                pass
        if ok_cached:
            cached += 1
        else:
            todo.append(d)
    chunks = _half_month_chunks(todo)
    print(f"[SZSE] total={len(dates)}, cached={cached}, todo={len(todo)}, chunks={len(chunks)}", flush=True)
    if not chunks:
        return {"total": len(dates), "cached": cached, "fetched_days": 0, "failed_chunks": []}
    def _worker(span: Tuple[str, str]) -> Tuple[Tuple[str, str], bool, int, str]:
        try:
            saved = 0
            for d_iso, sh_map in sorted(fetch_szse_hist_range(span[0], span[1], max_retries=3).items()):
                if len(sh_map) >= SZSE_HIST_MIN_COUNT:
                    _save_szse_archive(d_iso, sh_map, CACHE_SZSE_DIR, source="szse.scsj_fund_jjgm")
                    saved += 1
            return span, True, saved, ""
        except Exception as exc:
            return span, False, 0, str(exc)
    fetched_days, failed_chunks = 0, []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        for fut in concurrent.futures.as_completed([pool.submit(_worker, sp) for sp in chunks]):
            sp, ok, saved, err = fut.result()
            if ok:
                fetched_days += saved
            else:
                failed_chunks.append(f"{sp[0]}..{sp[1]}")
                print(f"[SZSE] FAIL {sp[0]}..{sp[1]}: {err}", flush=True)
    print(f"[SZSE] done fetched_days={fetched_days}, failed_chunks={len(failed_chunks)}", flush=True)
    return {"total": len(dates), "cached": cached, "fetched_days": fetched_days, "failed_chunks": sorted(failed_chunks)}

def fetch_szse_latest_standalone(archive_dir: Optional[Path] = None) -> Tuple[str, Dict[str, float]]:
    target_dir, waits = archive_dir or CACHE_SZSE_DIR, (1.0, 2.5, 5.0)
    def _meta():
        js = json.loads(_http_get(SZSE_META_URL, SZSE_HDR, 20).decode("utf-8", "ignore"))
        sub = str(((js[0] if js else {}).get("metadata") or {}).get("subname") or "").strip()
        if _DATE_ISO_RE.match(sub):
            dt.date.fromisoformat(sub)
            return True, sub
        return False, f"invalid_subname:{sub!r}"
    def _xlsx():
        parsed = _parse_szse_xlsx(_http_get(SZSE_XLSX_URL, SZSE_HDR, 30))
        return (True, parsed) if len(parsed) >= SZSE_MIN_COUNT else (False, f"too_few_rows:{len(parsed)}")
    official_date = _retry(_meta, 3, "取深交所官方份额元数据日期失败：", lambda i: waits[i])
    shares = _retry(_xlsx, 3, "取深交所官方份额 xlsx 失败：", lambda i: waits[i])
    _save_szse_archive(official_date, shares, target_dir)
    return official_date, shares

# 3. eltdx 不复权收盘价与指数日线
def _registry_symbols(registry: Dict[str, Any]) -> List[str]:
    syms, seen = ["sh880008"], {"sh880008"}
    for idx in registry["indices"]:
        for s in ([idx["tdx_code"]] if idx.get("tdx_code") else []) + [f"sh{c}" for c in idx["sh_etfs"]] + [f"sz{c}" for c in idx["sz_etfs"]]:
            if s not in seen:
                syms.append(s); seen.add(s)
    return syms

def load_or_fetch_prices(registry: Dict[str, Any], start_date: str = "2023-09-20", end_date: Optional[str] = None, force: bool = False) -> Dict[str, Any]:
    all_syms = _registry_symbols(registry)
    if CACHE_PRICES_PATH.is_file() and not force:
        cached = json.loads(CACHE_PRICES_PATH.read_text(encoding="utf-8"))
        if (end_date is None or (cached.get("last_date", "") >= end_date)) and set(all_syms).issubset(set(cached.get("symbols", {}).keys())):
            return cached
    from eltdx import TdxClient
    client = TdxClient()
    print(f"[eltdx] fetching unadjusted daily bars for {len(all_syms)} symbols...", flush=True)
    t0, symbols_out = time.perf_counter(), {}
    for sym in all_syms:
        try:
            recs = {}
            for b in client.bars.get(sym, period="day", count=800).bars:
                d = b.time.strftime("%Y-%m-%d")
                if d >= start_date and (not end_date or d <= end_date):
                    recs[d] = {"close": round(float(b.close), 4), "amount": round(float(b.amount), 2)}
            symbols_out[sym] = recs
        except Exception as exc:
            print(f"[eltdx] WARN {sym}: {exc}", flush=True)
            symbols_out[sym] = {}
    hs300_dates = sorted(symbols_out.get("sh000300", {}).keys())
    last_date = hs300_dates[-1] if hs300_dates else ""
    doc = {
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "eltdx.bars.get(period='day', unadjusted)",
        "last_date": last_date, "count": len(symbols_out), "symbols": symbols_out,
    }
    _atomic_write_json(CACHE_PRICES_PATH, doc)
    print(f"[eltdx] done {len(symbols_out)} symbols in {time.perf_counter() - t0:.1f}s (last={last_date})", flush=True)
    return doc

# 4. 东财 LTSZ & 5. 东财 gmbd & 6. C 级 .cah L2
def load_or_fetch_em_ltsz(force: bool = False) -> Dict[str, float]:
    if CACHE_LTSZ_PATH.is_file() and not force:
        doc = json.loads(CACHE_LTSZ_PATH.read_text(encoding="utf-8"))
        if doc.get("ltsz_yi") and len(doc["ltsz_yi"]) > 500:
            return doc["ltsz_yi"]
    ltsz_yi: Dict[str, float] = {}
    for page in (1, 2):
        url = f"https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPTA_RZRQ_LSHJ&columns=DIM_DATE,LTSZ&pageNumber={page}&pageSize=500&sortColumns=DIM_DATE&sortTypes=-1"
        for attempt in range(3):
            try:
                rows = ((json.loads(_http_get(url, EM_DATA_HDR, 20).decode("utf-8", "ignore")).get("result") or {}).get("data")) or []
                for r in rows:
                    d, v = str(r.get("DIM_DATE") or "")[:10], r.get("LTSZ")
                    if len(d) == 10 and v is not None:
                        ltsz_yi[d] = round(float(v) / 1e8, 2)
                break
            except Exception as exc:
                if attempt == 2:
                    print(f"[EM LTSZ] WARN page {page}: {exc}", flush=True)
                time.sleep(1.0 * (attempt + 1))
    if ltsz_yi:
        _atomic_write_json(CACHE_LTSZ_PATH, {"fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"), "source": "eastmoney.RPTA_RZRQ_LSHJ::LTSZ", "count": len(ltsz_yi), "ltsz_yi": dict(sorted(ltsz_yi.items()))})
        print(f"[EM LTSZ] fetched {len(ltsz_yi)} days ({min(ltsz_yi)}..{max(ltsz_yi)})", flush=True)
    return ltsz_yi

def fetch_gmbd_one(code: str) -> List[Dict[str, Any]]:
    url = f"https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=gmbd&code={code}&mode=0"
    for attempt in range(3):
        try:
            raw = _http_get(url, EM_HDR, 15).decode("utf-8", "ignore")
            rows = []
            for tr in re.findall(r"<tr>(.*?)</tr>", raw, flags=re.S):
                tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)
                if len(tds) >= 5:
                    d = re.sub(r"<[^>]+>", "", tds[0]).strip()
                    if _DATE_ISO_RE.match(d) and d[5:] in ("03-31", "06-30", "09-30", "12-31"):
                        sh = _parse_float(tds[3])
                        if sh is not None:
                            rows.append({"date": d, "end_shares_yi": sh, "net_asset_yi": _parse_float(tds[4])})
            rows.sort(key=lambda x: x["date"])
            return rows
        except Exception:
            time.sleep(0.8 * (attempt + 1))
    return []

def load_or_fetch_gmbd(registry: Dict[str, Any], force: bool = False) -> Dict[str, List[Dict[str, Any]]]:
    sz_codes = list(dict.fromkeys(c for idx in registry["indices"] for c in idx["sz_etfs"]))
    cached: Dict[str, List[Dict[str, Any]]] = json.loads(CACHE_GMBD_PATH.read_text(encoding="utf-8")).get("gmbd") or {} if (CACHE_GMBD_PATH.is_file() and not force) else {}
    todo = [c for c in sz_codes if c not in cached]
    if not todo:
        return cached
    print(f"[EM gmbd] fetching quarterly anchors for {len(todo)} SZSE ETFs...", flush=True)
    t0 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(fetch_gmbd_one, c): c for c in todo}
        for fut in concurrent.futures.as_completed(futs):
            c = futs[fut]
            try:
                cached[c] = fut.result()
            except Exception as exc:
                print(f"[EM gmbd] WARN {c}: {exc}", flush=True)
                cached[c] = []
    _atomic_write_json(CACHE_GMBD_PATH, {"fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"), "source": "eastmoney.fundf10.gmbd", "count": len(cached), "gmbd": cached})
    print(f"[EM gmbd] done {len(todo)} ETFs in {time.perf_counter() - t0:.1f}s", flush=True)
    return cached

def _parse_cah_88b(blob: bytes) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for off in range(0, (len(blob) // 88) * 88, 88):
        d_int, _vol, amt = struct.unpack_from("<IIf", blob, off)
        if amt <= 0 or d_int < 19900101:
            continue
        b_seg = struct.unpack_from("<16H", blob, off + 0x2C)
        if sum(b_seg) <= 0:
            continue
        s = amt / 50000.0
        main_buy = ((b_seg[0] - b_seg[1]) + 0.20 * (b_seg[4] - b_seg[5])) * s
        act_buy = ((b_seg[2] - b_seg[3]) + 0.30 * (b_seg[6] - b_seg[7]) + 0.20 * ((b_seg[10] - b_seg[11]) + (b_seg[14] - b_seg[15]))) * s
        net_yuan = 0.30 * main_buy + 0.70 * act_buy
        ds = str(d_int)
        out.append({"date": f"{ds[:4]}-{ds[4:6]}-{ds[6:8]}", "main_wan": net_yuan * 1e-4, "zc_pct": net_yuan / amt * 100.0})
    out.sort(key=lambda x: x["date"])
    return out

def load_or_fetch_cah_l2_159915(start_date: str, end_date: str, force: bool = False) -> Dict[str, Any]:
    if CACHE_L2_PATH.is_file() and not force:
        doc = json.loads(CACHE_L2_PATH.read_text(encoding="utf-8"))
        if doc.get("series"):
            return doc
    tools_l2_dir = WS / "Hubagent" / "01" / "_tools"
    if not tools_l2_dir.is_dir():
        return {"code": "159915", "name": "创业板ETF易方达", "note": "独立模式无 7709 .cah L2 辅线", "series": []}
    if str(tools_l2_dir) not in sys.path:
        sys.path.insert(0, str(tools_l2_dir))
    try:
        import l2_mf  # noqa: PLC0415
        recs = _parse_cah_88b(l2_mf.fetch_cah_live("sz", "159915", records=1400))
    except Exception as exc:
        print(f"[L2 .cah] WARN sz159915 fetch failed: {exc}", flush=True)
        return json.loads(CACHE_L2_PATH.read_text(encoding="utf-8")) if CACHE_L2_PATH.is_file() else {"code": "159915", "name": "创业板ETF易方达", "note": "7709 .cah L2主力资金暂不可用", "series": []}
    rows, cum_yi = [], 0.0
    for r in recs:
        if start_date <= r["date"] <= end_date:
            main_yi = round(r["main_wan"] / 1e4, 3)
            cum_yi = round(cum_yi + main_yi, 3)
            rows.append({"d": r["date"], "main_yi": main_yi, "zc_pct": round(r["zc_pct"], 2), "cum_yi": cum_yi})
    doc = {"fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"), "code": "159915", "name": "创业板ETF易方达", "note": "7709 .cah L2主力资金日频代理（亿元，仅作情绪与资金流辅线，不替代真实份额）", "series": rows}
    _atomic_write_json(CACHE_L2_PATH, doc)
    print(f"[L2 .cah] sz159915 fetched {len(rows)} days", flush=True)
    return doc

# 7. 核心计算引擎
def detect_split_day_price_mults(
    codes: List[str], dates: List[str], exchange_shares: Dict[str, Dict[str, float]],
    prices: Dict[str, Dict[str, Dict[str, float]]], prefix: str = "sh",
) -> Dict[Tuple[str, str], float]:
    mults: Dict[Tuple[str, str], float] = {}
    for c in codes:
        p_map = prices.get(f"{prefix}{c}") or {}
        for i in range(1, len(dates) - 1):
            d_prev, d_cur, d_next = dates[i - 1], dates[i], dates[i + 1]
            p_cur, p_next = (p_map.get(d_cur) or {}).get("close"), (p_map.get(d_next) or {}).get("close")
            sh_prev, sh_cur = (exchange_shares.get(d_prev) or {}).get(c, 0.0), (exchange_shares.get(d_cur) or {}).get(c, 0.0)
            if p_cur and p_next and sh_prev > 0 and sh_cur > 0:
                px_jump, sh_jump = p_next / p_cur, sh_cur / sh_prev
                if (px_jump > 1.75 and sh_jump < 0.62) or (px_jump < 0.58 and sh_jump > 1.75):
                    mults[(c, d_cur)] = float(round(px_jump) if px_jump > 1 else (1.0 / round(1.0 / px_jump)))
    return mults

def _compute_latest_summary(series: List[Dict[str, Any]], latest_sh_aum: float, latest_sz_aum: float, latest_denom: float) -> Dict[str, Any]:
    if not series:
        return {}
    last = series[-1]
    p_cur = last["p"]
    p_vals = [x["p"] for x in series if x.get("p") is not None]
    def _chg(k: int) -> Optional[float]:
        return round(p_cur - series[-1 - k]["p"], 4) if (len(series) > k and series[-1 - k].get("p") is not None and p_cur is not None) else None
    if len(series) < 60:
        chg_1d = round(series[-1]["p"] - series[-2]["p"], 4) if (len(series) >= 2 and not series[-1].get("anchor") and not series[-2].get("anchor")) else None
        chg_5d = chg_20d = None
    else:
        chg_1d, chg_5d, chg_20d = _chg(1), _chg(5), _chg(20)
    max_pt, min_pt = max(series, key=lambda x: x["p"]), min(series, key=lambda x: x["p"])
    return {
        "date": last["d"], "pen_pct": round(p_cur, 4), "chg_1d_pp": chg_1d, "chg_5d_pp": chg_5d, "chg_20d_pp": chg_20d,
        "pen_sh_pct": round(last["p_sh"], 4) if last.get("p_sh") is not None else None,
        "pen_alt_pct": round(last["p_alt"], 4) if last.get("p_alt") is not None else None,
        "aum_yi": round(last["aum"], 2), "sh_aum_yi": round(latest_sh_aum, 2), "sz_aum_yi": round(latest_sz_aum, 2),
        "denom_yi": round(latest_denom, 2), "index_close": round(last["idx"], 2) if last.get("idx") is not None else None,
        "max_3y": {"val": round(max_pt["p"], 4), "date": max_pt["d"]},
        "min_3y": {"val": round(min_pt["p"], 4), "date": min_pt["d"]},
        "pctile_3y": round(sum(1 for v in p_vals if v <= p_cur) / len(p_vals) * 100.0, 1) if p_vals else 0.0,
    }

def _build_index_daily_mv(
    idx_cfg: Dict[str, Any], all_dates: List[str], calc_dates: List[str],
    sse_shares: Dict[str, Dict[str, float]], szse_official: Dict[str, Dict[str, float]],
    prices: Dict[str, Dict[str, Dict[str, float]]], gmbd: Dict[str, List[Dict[str, Any]]],
    split_mults: Dict[Tuple[str, str], float], sz_split_mults: Optional[Dict[Tuple[str, str], float]] = None,
) -> Dict[str, Any]:
    sz_split = sz_split_mults or {}
    grade, sh_codes, sz_codes = idx_cfg["precision_grade"], idx_cfg["sh_etfs"], idx_cfg["sz_etfs"]
    tdx_code, div_ff, div_adj = idx_cfg.get("tdx_code"), idx_cfg.get("div_ff"), idx_cfg.get("div_adj")
    sh_mv_daily = {
        d: sum(
            (sse_shares.get(d) or {}).get(c, 0.0) * p["close"] * split_mults.get((c, d), 1.0)
            for c in sh_codes
            if (sse_shares.get(d) or {}).get(c, 0.0) > 0 and (p := (prices.get(f"sh{c}") or {}).get(d))
        )
        for d in all_dates
    }
    date_objs = {d: dt.date.fromisoformat(d) for d in all_dates}
    sz_mv_daily: Dict[str, float] = {d: 0.0 for d in calc_dates}
    sz_anchor_dates: set[str] = set()
    c_quarter_mv: Dict[str, float] = {}
    calc_set = set(calc_dates)
    if sz_codes:
        use_ratio = grade in ("A", "B") and bool(sh_codes)
        for c in sz_codes:
            p_map = prices.get(f"sz{c}") or {}
            first_px = min(p_map) if p_map else "2099-01-01"
            pts: List[Tuple[dt.date, float]] = []
            seen_t: set[str] = set()
            for item in gmbd.get(c) or []:
                qd, sh_yi = item["date"], item.get("end_shares_yi")
                if not qd or sh_yi is None or qd < "2023-09-30":
                    continue
                t_anc = Q3_2023_ANCHOR_DATE if qd == "2023-09-30" else _nearest_le_date(calc_dates, qd)
                if not t_anc:
                    continue
                px = (p_map.get(t_anc) or {}).get("close")
                if use_ratio:
                    if t_anc in seen_t or (qd < first_px and qd != "2023-09-30") or (qd == "2023-09-30" and first_px > DEFAULT_START_DATE):
                        continue
                    sh_base = sh_mv_daily.get(t_anc, 0.0)
                    if sh_base <= 0:
                        continue
                    sz_anc = float(sh_yi) * px if (px and px > 0) else (float(item["net_asset_yi"]) if item.get("net_asset_yi") else None)
                    if sz_anc is None:
                        continue
                    seen_t.add(t_anc); sz_anchor_dates.add(t_anc)
                    pts.append((dt.date.fromisoformat(t_anc), sz_anc / sh_base))
                else:
                    if t_anc in calc_set and px and px > 0:
                        c_quarter_mv[t_anc] = c_quarter_mv.get(t_anc, 0.0) + float(sh_yi) * px
                        sz_anchor_dates.add(t_anc)
                    pts.append((dt.date.fromisoformat(t_anc), float(sh_yi)))
            for off_d in sorted(szse_official):
                if c not in szse_official[off_d]:
                    continue
                if use_ratio:
                    px = (p_map.get(off_d) or {}).get("close")
                    if off_d in sh_mv_daily and sh_mv_daily[off_d] > 0 and px and px > 0:
                        pts.append((dt.date.fromisoformat(off_d), szse_official[off_d][c] * px / sh_mv_daily[off_d]))
                else:
                    pts.append((dt.date.fromisoformat(off_d), szse_official[off_d][c]))
            pts.sort(key=lambda x: x[0])
            for d in calc_dates:
                if d < first_px or not (p_rec := p_map.get(d)):
                    continue
                if d in szse_official and c in szse_official[d]:
                    sz_mv_daily[d] += szse_official[d][c] * p_rec["close"] * sz_split.get((c, d), 1.0)
                elif pts:
                    val = _interp_date_pts(pts, date_objs[d])
                    sz_mv_daily[d] += (sh_mv_daily.get(d, 0.0) * val) if use_ratio else (val * p_rec["close"])
    total_mv_daily = {d: sh_mv_daily.get(d, 0.0) + sz_mv_daily.get(d, 0.0) for d in calc_dates}
    series: List[Dict[str, Any]] = []
    idx_prices = prices.get(tdx_code) or {} if tdx_code else {}
    if div_ff and tdx_code:
        has_alt = bool(div_adj and abs(float(div_adj) - float(div_ff)) > 1e-6)
        iter_dates = sorted(set(c_quarter_mv) | (set(szse_official) & calc_set)) if grade == "C" else calc_dates
        for d in iter_dates:
            idx_rec = idx_prices.get(d)
            if not idx_rec or idx_rec["close"] <= 0:
                continue
            idx_c = idx_rec["close"]
            denom_ff = idx_c * div_ff
            if grade == "C":
                is_off = d in szse_official
                aum, src, is_anc = (sz_mv_daily[d], "official_szse", False) if is_off else (c_quarter_mv[d], "quarterly_anchor", True)
                series.append({"d": d, "p": round(aum / denom_ff * 100.0, 4), "p_sh": None, "p_alt": None, "aum": round(aum, 2), "idx": round(idx_c, 2), "src": src, "anchor": is_anc})
            else:
                denom_adj = idx_c * div_adj if div_adj else denom_ff
                sh_mv, tot_mv = sh_mv_daily.get(d, 0.0), total_mv_daily[d]
                if not sh_codes:
                    src, p_sh_val, is_anc = ("official_szse" if d in szse_official else "quarterly_anchor"), None, (d not in szse_official)
                elif grade == "A":
                    src = "official_sse" if not sz_codes else ("dual_official" if d in szse_official else "sse_plus_sz_mv_ratio")
                    p_sh_val, is_anc = round(sh_mv / denom_ff * 100.0, 4), False
                else:
                    src = "dual_official" if d in szse_official else ("quarterly_anchor" if d in sz_anchor_dates else "sse_plus_sz_mv_ratio")
                    p_sh_val, is_anc = round(sh_mv / denom_ff * 100.0, 4), (d in sz_anchor_dates)
                series.append({
                    "d": d, "p": round(tot_mv / denom_ff * 100.0, 4), "p_sh": p_sh_val,
                    "p_alt": round(tot_mv / denom_adj * 100.0, 4) if has_alt else None,
                    "aum": round(tot_mv, 2), "idx": round(idx_c, 2), "src": src, "anchor": is_anc,
                })
    return {"sh_mv_daily": sh_mv_daily, "sz_mv_daily": sz_mv_daily, "total_mv_daily": total_mv_daily, "series": series}

def _build_top_etfs(
    idx_cfgs: List[Dict[str, Any]], last_date: str, prev_date: Optional[str],
    sse_shares: Dict[str, Dict[str, float]], szse_official: Dict[str, Dict[str, float]],
    prices: Dict[str, Dict[str, Dict[str, float]]], limit: int = 12,
) -> List[Dict[str, Any]]:
    rows, seen = [], set()
    sh_cur, sh_prv = sse_shares.get(last_date) or {}, (sse_shares.get(prev_date) or {}) if prev_date else {}
    sz_cur, sz_prv = szse_official.get(last_date) or {}, (szse_official.get(prev_date) or {}) if prev_date else {}
    for cfg in idx_cfgs:
        names, hnotes = cfg.get("etf_names") or {}, cfg.get("huijin_etf_notes") or {}
        for ex, codes, cur_map, prv_map in (("SH", cfg["sh_etfs"], sh_cur, sh_prv), ("SZ", cfg["sz_etfs"], sz_cur, sz_prv)):
            for c in codes:
                if c in seen:
                    continue
                seen.add(c)
                px = ((prices.get(f"{ex.lower()}{c}") or {}).get(last_date) or {}).get("close")
                sh_yi = cur_map.get(c)
                if px is None or sh_yi is None:
                    continue
                prv_sh = prv_map.get(c)
                rows.append({
                    "code": c, "name": names.get(c, c), "ex": ex, "index_name": cfg["name"],
                    "aum_yi": round(sh_yi * px, 2), "shares_yi": round(sh_yi, 3),
                    "chg_1d_yi": round((sh_yi - prv_sh) * px, 2) if prv_sh is not None else None,
                    "close": round(px, 3), "huijin_note": hnotes.get(c, ""),
                })
    rows.sort(key=lambda r: r["aum_yi"], reverse=True)
    return rows[:limit]

def _build_sentinel(
    registry: Dict[str, Any], last_date: str, prev_date: Optional[str], date_5d_ago: Optional[str],
    sse_shares: Dict[str, Dict[str, float]], szse_official: Dict[str, Dict[str, float]],
    prices: Dict[str, Dict[str, Dict[str, float]]], watch_results: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    core_sec_codes = {c for idx in registry["indices"] if idx.get("include_in_all_a") for c in (idx["sh_etfs"] + idx["sz_etfs"])}
    watch_indices = []
    for idx in registry["indices"]:
        if idx.get("tier") != "watch":
            continue
        res = watch_results.get(idx["id"]) or {}
        ser = res.get("series") or []
        if not ser:
            continue
        sh_tot = (res.get("sh_mv_daily") or {}).get(last_date, 0.0)
        tot = (res.get("total_mv_daily") or {}).get(last_date, 0.0)
        latest = _compute_latest_summary(ser, sh_tot, (res.get("sz_mv_daily") or {}).get(last_date, 0.0), (ser[-1]["idx"] * idx["div_ff"]) if (ser[-1].get("idx") and idx.get("div_ff")) else 0.0)
        watch_indices.append({
            "id": idx["id"], "name": idx["name"], "short_name": idx["short_name"], "precision_grade": idx["precision_grade"],
            "etf_count": len(idx["sh_etfs"]) + len(idx["sz_etfs"]), "aum_yi": latest.get("aum_yi"), "pen_pct": latest.get("pen_pct"),
            "chg_1d_pp": latest.get("chg_1d_pp"), "chg_5d_pp": latest.get("chg_5d_pp"),
            "sh_share_pct": round(sh_tot / tot * 100.0, 1) if tot > 0 else 0.0, "note": (idx.get("huijin_anchor") or {}).get("note", ""),
        })
    anomalies: List[Dict[str, Any]] = []
    if ETF_SNAPSHOT_PATH.is_file():
        try:
            snap = json.loads(ETF_SNAPSHOT_PATH.read_text(encoding="utf-8"))
            sh_cur, sh_prv, sh_5d = sse_shares.get(last_date) or {}, (sse_shares.get(prev_date) or {}) if prev_date else {}, (sse_shares.get(date_5d_ago) or {}) if date_5d_ago else {}
            sz_cur, sz_prv = szse_official.get(last_date) or {}, (szse_official.get(prev_date) or {}) if prev_date else {}
            for r in snap.get("rows") or []:
                full_code = str(r.get("code") or "")
                if r.get("cat") != "宽基" or len(full_code) != 8:
                    continue
                ex, code, px = full_code[:2].upper(), full_code[2:], float(r.get("close") or 0.0)
                if code in core_sec_codes or px <= 0:
                    continue
                cur_sh, prv_sh, d5_sh = (sh_cur.get(code), sh_prv.get(code), sh_5d.get(code)) if ex == "SH" else (sz_cur.get(code), sz_prv.get(code), None)
                if cur_sh is None or cur_sh <= 0:
                    continue
                chg_1d_sh = round(cur_sh - prv_sh, 3) if prv_sh is not None else None
                chg_1d_yi = round(chg_1d_sh * px, 2) if chg_1d_sh is not None else None
                chg_5d_yi = round((cur_sh - d5_sh) * px, 2) if d5_sh is not None else None
                vol_ratio, tail30, amt_yi = r.get("ratio"), r.get("tail30_ratio"), float(r.get("amount") or 0.0) / 1e8
                reasons = [
                    msg for cond, msg in (
                        (chg_1d_sh is not None and chg_1d_sh >= 5.0, f"单日净申购+{chg_1d_sh:.2f}亿份" if chg_1d_sh is not None else ""),
                        (chg_1d_yi is not None and chg_1d_yi >= 15.0, f"单日净流入+{chg_1d_yi:.1f}亿" if chg_1d_yi is not None else ""),
                        (chg_5d_yi is not None and chg_5d_yi >= 15.0, f"5日净流入+{chg_5d_yi:.1f}亿" if chg_5d_yi is not None else ""),
                        (vol_ratio is not None and float(vol_ratio) >= 2.0 and amt_yi >= 1.5 and (chg_1d_yi is None or chg_1d_yi >= 0), f"放量{float(vol_ratio):.1f}倍" if vol_ratio is not None else ""),
                    ) if cond
                ]
                if reasons:
                    anomalies.append({
                        "code": code, "name": r.get("name") or code, "ex": ex, "aum_yi": round(cur_sh * px, 2),
                        "shares_yi": round(cur_sh, 3), "chg_1d_shares_yi": chg_1d_sh, "chg_1d_yi": chg_1d_yi, "chg_5d_yi": chg_5d_yi,
                        "vol_ratio": round(float(vol_ratio), 2) if vol_ratio is not None else None,
                        "tail30_ratio": round(float(tail30), 3) if tail30 is not None else None, "reasons": reasons,
                    })
            anomalies.sort(key=lambda x: (abs(x["chg_1d_yi"] or 0.0), abs(x["chg_5d_yi"] or 0.0), x["aum_yi"]), reverse=True)
            anomalies = anomalies[:15]
        except Exception as exc:
            print(f"[sentinel] WARN scan failed: {exc}", flush=True)
    return {
        "as_of": last_date, "watch_indices": watch_indices, "anomalies": anomalies,
        "excluded_indices": registry.get("excluded_indices") or [], "governance_notes": registry.get("governance_notes") or [],
    }

def _build_volume_baselines(registry: Dict[str, Any], calc_dates: List[str], prices: Dict[str, Dict[str, Dict[str, float]]], window: int = 20) -> Dict[str, Any]:
    recent = calc_dates[-window:] if len(calc_dates) >= window else list(calc_dates)
    out_indices = []
    for cfg in registry["indices"]:
        if cfg.get("tier") not in ("core", "watch"):
            continue
        names, hnotes, etf_rows, tot_avg20 = cfg.get("etf_names") or {}, cfg.get("huijin_etf_notes") or {}, [], 0.0
        for ex, codes in (("SH", cfg["sh_etfs"]), ("SZ", cfg["sz_etfs"])):
            for c in codes:
                p_map = prices.get(f"{ex.lower()}{c}") or {}
                amts = [float(p_map[d]["amount"]) / 1e8 for d in recent if d in p_map and p_map[d].get("amount") and float(p_map[d]["amount"]) > 0]
                if not amts:
                    continue
                avg20_yi = sum(amts) / len(amts)
                tot_avg20 += avg20_yi
                if avg20_yi >= 0.3:
                    etf_rows.append({"code": c, "ts_code": f"{c}.{ex}", "name": names.get(c, c), "avg20_yi": round(avg20_yi, 2), "huijin_core": c in hnotes})
        etf_rows.sort(key=lambda r: r["avg20_yi"], reverse=True)
        out_indices.append({"id": cfg["id"], "short_name": cfg.get("short_name") or cfg["name"], "tier": cfg.get("tier"), "avg20_yi": round(tot_avg20, 2), "etfs": etf_rows[:6]})
    return {"as_of": recent[-1] if recent else "", "window_days": len(recent), "indices": out_indices}

def build_artifact(start_date: str = DEFAULT_START_DATE, end_date: Optional[str] = None, force_prices: bool = False) -> Dict[str, Any]:
    registry = load_registry()
    prices = load_or_fetch_prices(registry, start_date="2023-09-20", end_date=end_date, force=force_prices)["symbols"]
    calc_dates = [d for d in sorted(prices.get("sh000300", {})) if d >= start_date and (not end_date or d <= end_date)]
    if not calc_dates:
        raise RuntimeError("eltdx sh000300 返回空交易日序列")
    ensure_sse_cache([Q3_2023_ANCHOR_DATE] + calc_dates, max_workers=5)
    sse_shares = load_sse_cache([Q3_2023_ANCHOR_DATE] + calc_dates)
    calc_dates = [d for d in calc_dates if d in sse_shares]
    if not calc_dates:
        raise RuntimeError("无可用上交所官方份额缓存日期")
    all_dates = [Q3_2023_ANCHOR_DATE] + calc_dates
    ensure_szse_cache(all_dates, max_workers=4)
    szse_official = load_szse_archives()
    last_date, prev_date, date_5d_ago = calc_dates[-1], (calc_dates[-2] if len(calc_dates) >= 2 else None), (calc_dates[-6] if len(calc_dates) >= 6 else None)
    ltsz_map = load_or_fetch_em_ltsz()
    gmbd = load_or_fetch_gmbd(registry)
    l2_159915 = load_or_fetch_cah_l2_159915(calc_dates[0], last_date)
    split_mults = detect_split_day_price_mults(sorted({c for i in registry["indices"] for c in i["sh_etfs"]}), all_dates, sse_shares, prices, "sh")
    sz_split_mults = detect_split_day_price_mults(sorted({c for i in registry["indices"] for c in i["sz_etfs"]}), all_dates, szse_official, prices, "sz")
    if split_mults:
        print(f"[split-guard SH] detected {len(split_mults)} split days: {list(split_mults.items())[:6]}", flush=True)
    if sz_split_mults:
        print(f"[split-guard SZ] detected {len(sz_split_mults)} split days: {list(sz_split_mults.items())[:6]}", flush=True)
    idx_by_id = {cfg["id"]: cfg for cfg in registry["indices"]}
    idx_results = {cfg["id"]: _build_index_daily_mv(cfg, all_dates, calc_dates, sse_shares, szse_official, prices, gmbd, split_mults, sz_split_mults) for cfg in registry["indices"]}
    idx_880008 = prices.get("sh880008") or {}
    all_a_denom: Dict[str, float] = {}
    last_ltsz = last_880008 = None
    for d in calc_dates:
        c8 = (idx_880008.get(d) or {}).get("close")
        if d in ltsz_map and ltsz_map[d] > 0:
            ltsz_val = last_ltsz = ltsz_map[d]
            if c8 and c8 > 0:
                last_880008 = c8
        elif last_ltsz and last_880008 and c8 and c8 > 0:
            ltsz_val = last_ltsz * (c8 / last_880008)
        else:
            ltsz_val = last_ltsz or 880000.0
        all_a_denom[d] = ltsz_val * ALL_A_FF_RATIO
    core_sec_cfgs = [c for c in registry["indices"] if c.get("include_in_all_a")]
    watch_cfgs = [c for c in registry["indices"] if c.get("tier") == "watch"]
    check_codes: set[str] = set()
    all_a_sh_cnt = all_a_sz_cnt = 0
    for c in core_sec_cfgs:
        for code in c["sh_etfs"]:
            assert code not in check_codes, f"Duplicate SH ETF in all_a: {code}"
            check_codes.add(code); all_a_sh_cnt += 1
        for code in c["sz_etfs"]:
            assert code not in check_codes, f"Duplicate SZ ETF in all_a: {code}"
            check_codes.add(code); all_a_sz_cnt += 1
    all_a_series, all_a_sh_mv, all_a_sz_mv = [], {}, {}
    for d in calc_dates:
        sh_sum = sum(idx_results[c["id"]]["sh_mv_daily"].get(d, 0.0) for c in core_sec_cfgs)
        sz_sum = sum(idx_results[c["id"]]["sz_mv_daily"].get(d, 0.0) for c in core_sec_cfgs)
        tot_sum = sh_sum + sz_sum
        watch_sum = sum(idx_results[c["id"]]["total_mv_daily"].get(d, 0.0) for c in watch_cfgs)
        denom, c8 = all_a_denom[d], (idx_880008.get(d) or {}).get("close")
        all_a_sh_mv[d], all_a_sz_mv[d] = sh_sum, sz_sum
        all_a_series.append({
            "d": d, "p": round(tot_sum / denom * 100.0, 4), "p_sh": round(sh_sum / denom * 100.0, 4),
            "p_alt": round((tot_sum + watch_sum) / denom * 100.0, 4), "aum": round(tot_sum, 2),
            "idx": round(c8, 2) if c8 else None, "src": "dual_official" if d in szse_official else "sse_plus_sz_mv_ratio", "anchor": False,
        })
    tot_last = all_a_sh_mv[last_date] + all_a_sz_mv[last_date]
    style_breakdown = []
    for b_key, b_label in STYLE_LABELS:
        b_cfgs = [c for c in core_sec_cfgs if c.get("style_bucket") == b_key]
        aum_cur = sum(idx_results[c["id"]]["total_mv_daily"].get(last_date, 0.0) for c in b_cfgs)
        aum_1d = sum(idx_results[c["id"]]["total_mv_daily"].get(prev_date, 0.0) for c in b_cfgs) if prev_date else None
        aum_5d = sum(idx_results[c["id"]]["total_mv_daily"].get(date_5d_ago, 0.0) for c in b_cfgs) if date_5d_ago else None
        style_breakdown.append({
            "key": b_key, "label": b_label, "aum_yi": round(aum_cur, 2),
            "share_pct": round(aum_cur / tot_last * 100.0, 2) if tot_last > 0 else 0.0,
            "chg_1d_yi": round(aum_cur - aum_1d, 2) if aum_1d is not None else None,
            "chg_5d_yi": round(aum_cur - aum_5d, 2) if aum_5d is not None else None,
            "indices": [c["short_name"] for c in b_cfgs],
        })
    order = list(registry["core_order"])
    indices_out: Dict[str, Any] = {
        "all_a": {
            "id": "all_a", "name": "全A龙队宽基", "short_name": "全A", "index_code": "880008.SH", "precision_grade": "A",
            "precision_note": "10大龙队宽基（6核心+4次级）场内ETF严格去重汇总（沪深双所官档全3年日频）÷ 全A自由流通市值(东财LTSZ×0.495)",
            "div_ff": None, "div_adj": None, "etf_count": all_a_sh_cnt + all_a_sz_cnt, "sh_count": all_a_sh_cnt, "sz_count": all_a_sz_cnt,
            "sh_share_pct": round(all_a_sh_mv[last_date] / tot_last * 100.0, 1) if tot_last > 0 else 0.0,
            "alt_label": "含中证A500广义宽基", "style_breakdown": style_breakdown, "series": all_a_series, "l2_proxy": None,
            "latest": _compute_latest_summary(all_a_series, all_a_sh_mv[last_date], all_a_sz_mv[last_date], all_a_denom[last_date]),
            "top_etfs": _build_top_etfs(core_sec_cfgs, last_date, prev_date, sse_shares, szse_official, prices, limit=15),
        }
    }
    for idx_id in order:
        if idx_id == "all_a":
            continue
        cfg, res = idx_by_id[idx_id], idx_results[idx_id]
        sh_last, sz_last = res["sh_mv_daily"].get(last_date, 0.0), res["sz_mv_daily"].get(last_date, 0.0)
        tot_i = sh_last + sz_last
        idx_px = ((prices.get(cfg["tdx_code"]) or {}).get(last_date) or {}).get("close", 0.0)
        denom_last = idx_px * cfg["div_ff"] if (idx_px and cfg.get("div_ff")) else 0.0
        alt_label = "成分复算分母(Z哥口径)" if idx_id == "000300.SH" else (None if (cfg["precision_grade"] == "C" or not cfg.get("div_adj") or abs(float(cfg["div_adj"]) - float(cfg.get("div_ff") or 0.0)) < 1e-6) else "调整市值分母")
        indices_out[idx_id] = {
            "id": idx_id, "name": cfg["name"], "short_name": cfg["short_name"], "index_code": cfg["index_code"],
            "precision_grade": cfg["precision_grade"], "precision_note": cfg["precision_note"],
            "div_ff": cfg["div_ff"], "div_adj": cfg["div_adj"],
            "etf_count": len(cfg["sh_etfs"]) + len(cfg["sz_etfs"]), "sh_count": len(cfg["sh_etfs"]), "sz_count": len(cfg["sz_etfs"]),
            "sh_share_pct": round(sh_last / tot_i * 100.0, 1) if tot_i > 0 else 0.0, "alt_label": alt_label,
            "latest": _compute_latest_summary(res["series"], sh_last, sz_last, denom_last), "style_breakdown": None,
            "series": res["series"], "l2_proxy": l2_159915 if idx_id == "399006.SZ" else None,
            "top_etfs": _build_top_etfs([cfg], last_date, prev_date, sse_shares, szse_official, prices, limit=12),
        }
    artifact = {
        "ok": True, "available": True, "schema": 1,
        "meta": {
            "as_of": last_date, "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "range_start": calc_dates[0], "range_end": last_date, "trading_days": len(calc_dates),
            "share_release_note": "沪深官方份额于交易日盘后约 21:45–22:50 放数，盘中及放数前展示最近官档日定格值",
            "registry_version": registry.get("registry_version", "1.0.0"),
            "holdings_report_anchor": registry.get("holdings_report_anchor", ""),
            "next_audit_window": registry.get("next_audit_window", ""),
            "sim_replay": False, "watermark8": "",
        },
        "order": order, "indices": indices_out,
        "sentinel": _build_sentinel(registry, last_date, prev_date, date_5d_ago, sse_shares, szse_official, prices, idx_results),
        "volume_baselines": _build_volume_baselines(registry, calc_dates, prices, window=20),
        "live": {"available": False, "asof": "", "note": "收盘定格态（盘中由只读接口实时叠加龙头ETF行情）", "etfs": []},
    }
    _atomic_write_json(OUT_PATH, artifact)
    print(f"[DONE] wrote {OUT_PATH} ({OUT_PATH.stat().st_size / 1024.0:.1f} KB, as_of={last_date}, days={len(calc_dates)})", flush=True)
    return artifact

# 8. --update-today
def _find_prev_trade_day(target_iso: str, known_dates: Optional[List[str]] = None) -> Optional[str]:
    if known_dates and (prev := [d for d in known_dates if d < target_iso]):
        return prev[-1]
    if CACHE_SSE_DIR.is_dir() and (cached := sorted(p.stem for p in CACHE_SSE_DIR.glob("*.json") if p.stem < target_iso)):
        return cached[-1]
    d = dt.date.fromisoformat(target_iso)
    for _ in range(10):
        d -= dt.timedelta(days=1)
        if d.weekday() < 5:
            return d.isoformat()
    return None

def _standalone_build_dual_exchange(target_iso: str, known_dates: Optional[List[str]] = None) -> Dict[str, Any]:
    prev_iso = _find_prev_trade_day(target_iso, known_dates=known_dates)
    sse_status: Dict[str, Any] = {"status": "not_released", "date": None, "prev_date": prev_iso}
    sse_raw_today: Optional[Dict[str, float]] = None
    try:
        raw_today = fetch_sse_day_raw(target_iso, max_retries=3)
        raw_prev: Dict[str, float] = {}
        if prev_iso:
            p_prev = CACHE_SSE_DIR / f"{prev_iso}.json"
            if p_prev.is_file():
                try:
                    raw_prev = json.loads(p_prev.read_text(encoding="utf-8")).get("tot_vol_wan") or {}
                except Exception:
                    pass
            if not raw_prev:
                try:
                    raw_prev = fetch_sse_day_raw(prev_iso, max_retries=2)
                except Exception:
                    pass
        reasons, repeats, present = [], 0, 0
        for a in SSE_ANCHORS:
            cur, prv = raw_today.get(a), raw_prev.get(a)
            if cur is None:
                reasons.append(f"{a} 缺值")
            else:
                present += 1
                if prv is not None and abs(float(cur) - float(prv)) < 1e-6:
                    repeats += 1
        if present > 0 and repeats == present:
            reasons.append(f"锚点 {'/'.join(SSE_ANCHORS)} 全部与前一交易日相同（疑似 T-1 副本）")
        if reasons:
            sse_status = {"status": "stale_repeat", "date": None, "prev_date": prev_iso, "reason": "；".join(reasons)}
        else:
            sse_status = {"status": "ok", "date": target_iso, "prev_date": prev_iso, "count": len(raw_today)}
            sse_raw_today = raw_today
    except Exception as exc:
        msg = str(exc)
        sse_status = {"status": "not_released" if "empty_rows" in msg else "error", "date": None, "prev_date": prev_iso, "reason": msg}
    szse_status: Dict[str, Any] = {"status": "not_released", "date": None, "prev_date": prev_iso}
    existing_sz = load_szse_archives().get(target_iso)
    if existing_sz and len(existing_sz) >= SZSE_HIST_MIN_COUNT:
        szse_status = {"status": "ok", "date": target_iso, "prev_date": prev_iso, "count": len(existing_sz)}
    else:
        hist_hit = False
        try:
            day_sh = fetch_szse_hist_range(target_iso, target_iso, max_retries=2).get(target_iso)
            if day_sh and len(day_sh) >= SZSE_HIST_MIN_COUNT:
                _save_szse_archive(target_iso, day_sh, CACHE_SZSE_DIR, source="szse.scsj_fund_jjgm")
                szse_status = {"status": "ok", "date": target_iso, "prev_date": prev_iso, "count": len(day_sh)}
                hist_hit = True
        except Exception:
            pass
        if not hist_hit:
            try:
                live_date, live_shares = fetch_szse_latest_standalone(archive_dir=CACHE_SZSE_DIR)
                szse_status = (
                    {"status": "ok", "date": target_iso, "prev_date": prev_iso, "count": len(live_shares)}
                    if live_date == target_iso
                    else {"status": "date_mismatch", "date": live_date, "prev_date": prev_iso, "reason": f"深交所官网最新日期为 {live_date} ≠ 目标日 {target_iso}，拒绝跨日采用"}
                )
            except Exception as exc:
                szse_status = {"status": "error", "date": None, "prev_date": prev_iso, "reason": str(exc)}
    return {"date": target_iso, "prev_date": prev_iso, "exchange_status": {"sse": sse_status, "szse": szse_status}, "_sse_raw": sse_raw_today}

def _check_dual_exchange(target_iso: str, all_codes: Tuple[str, ...], known_dates: Optional[List[str]] = None) -> Dict[str, Any]:
    eso_file = WS / "engine" / "collectors" / "etf_share_official.py"
    if eso_file.is_file():
        if str(eso_file.parent) not in sys.path:
            sys.path.insert(0, str(eso_file.parent))
        import etf_share_official as eso  # noqa: PLC0415
        return eso.build_dual_exchange(target_iso, all_codes, szse_archive_dir=str(SZSE_ARCHIVE_DIR), allow_live_szse=True)
    return _standalone_build_dual_exchange(target_iso, known_dates=known_dates)

def _read_existing_as_of() -> str:
    if not OUT_PATH.is_file():
        return ""
    try:
        return str((json.loads(OUT_PATH.read_text(encoding="utf-8")).get("meta") or {}).get("as_of") or "")
    except Exception:
        return ""

def run_update_today(date_str: Optional[str] = None, wait_retry: bool = False, retry_interval: int = 600, max_retries: int = 4) -> int:
    target_iso = _norm_date_iso(date_str) if date_str else dt.date.today().isoformat()
    registry = load_registry()
    all_codes = tuple(sorted({c for idx in registry["indices"] for c in (idx["sh_etfs"] + idx["sz_etfs"])}))
    prices_refreshed = False
    if not OUT_PATH.is_file():
        print(f"[update-today] {OUT_PATH.name} 尚不存在，自动执行首跑初始化...", flush=True)
        build_artifact(force_prices=True)
        prices_refreshed = True
    existing_as_of = _read_existing_as_of()
    hs300_dates = sorted((load_or_fetch_prices(registry, start_date="2023-09-20", force=not prices_refreshed).get("symbols") or {}).get("sh000300", {}))
    past_days = [d for d in hs300_dates if DEFAULT_START_DATE <= d < target_iso]
    recent_tail = set(past_days[-10:])
    missing_past = [d for d in past_days if ((existing_as_of and d > existing_as_of) or d in recent_tail) and not (CACHE_SSE_DIR / f"{d}.json").is_file()]
    caught_up = False
    if missing_past:
        print(f"[update-today] 检测到缺失的近期沪市交易日 {missing_past}，自动补追上交所官档...", flush=True)
        caught_up = ensure_sse_cache(missing_past, max_workers=5).get("fetched", 0) > 0
    total_attempts = (max(0, int(max_retries)) + 1) if wait_retry else 1
    last_sse_st: Dict[str, Any] = {}
    last_szse_st: Dict[str, Any] = {}
    last_sse_raw: Optional[Dict[str, float]] = None
    for attempt in range(total_attempts):
        print(f"[update-today] attempt {attempt + 1}/{total_attempts} checking dual-exchange official release for {target_iso} ({len(all_codes)} ETFs)...", flush=True)
        rec = _check_dual_exchange(target_iso, all_codes, known_dates=hs300_dates)
        last_sse_st, last_szse_st = rec["exchange_status"]["sse"], rec["exchange_status"]["szse"]
        if rec.get("_sse_raw"):
            last_sse_raw = rec["_sse_raw"]
        sse_ok, szse_ok = last_sse_st.get("status") == "ok", last_szse_st.get("status") == "ok"
        print(f"[update-today] SSE={last_sse_st.get('status')} ({last_sse_st.get('date')}), SZSE={last_szse_st.get('status')} ({last_szse_st.get('date')})", flush=True)
        if sse_ok and (szse_ok or not wait_retry or attempt == total_attempts - 1):
            raw_sh = last_sse_raw or fetch_sse_day_raw(target_iso, max_retries=3)
            _write_sse_day(target_iso, raw_sh)
            print(f"[update-today] cached SSE {target_iso} ({len(raw_sh)} ETFs), rebuilding artifact...", flush=True)
            build_artifact(force_prices=target_iso not in hs300_dates)
            return 0
        if attempt < total_attempts - 1:
            print(f"[update-today] {target_iso} 官档未齐（SSE={last_sse_st.get('status')}, SZSE={last_szse_st.get('status')}），{retry_interval}s 后第 {attempt + 2}/{total_attempts} 次重试...", flush=True)
            time.sleep(max(1, int(retry_interval)))
    if caught_up:
        print("[update-today] 已补追缺失历史交易日，刷新产物（当日尚未放数不造假）...", flush=True)
        build_artifact(force_prices=False)
    print(f"[update-today] pending_today: {target_iso} 交易所尚未放数（SSE={last_sse_st.get('reason', last_sse_st.get('status'))}, SZSE={last_szse_st.get('reason', last_szse_st.get('status'))}），如实保留旧官档不造假，退出 0。", flush=True)
    return 0

# 9. --audit-holdings
def _fetch_cyrjg(code: str) -> Optional[Dict[str, Any]]:
    try:
        raw = _http_get(f"https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=cyrjg&code={code}", EM_HDR, 15).decode("utf-8", "ignore")
        for tr in re.findall(r"<tr>(.*?)</tr>", raw, flags=re.S):
            tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)
            if len(tds) >= 5:
                d = re.sub(r"<[^>]+>", "", tds[0]).strip()
                if _DATE_ISO_RE.match(d):
                    return {"report_date": d, "inst_pct": _parse_float(tds[1]), "indiv_pct": _parse_float(tds[2]), "total_shares_yi": _parse_float(tds[4])}
    except Exception:
        return None
    return None

def run_audit_holdings() -> int:
    registry = load_registry()
    print("=== 龙队多指数注册表 · 定期报告机构持仓占比审计（只读，不自动改写注册表）===", flush=True)
    print(f"注册表版本: {registry.get('registry_version')} | 当前锚点: {registry.get('holdings_report_anchor')}\n下次审计窗口: {registry.get('next_audit_window')}\n", flush=True)
    targets = [(idx["name"], c, (idx.get("etf_names") or {}).get(c, c)) for idx in registry["indices"] for c in (idx["sh_etfs"] + idx["sz_etfs"])[:2]]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(_fetch_cyrjg, c): (idx_nm, c, nm) for idx_nm, c, nm in targets}
        results = sorted(((*futs[f], f.result()) for f in concurrent.futures.as_completed(futs)), key=lambda x: (x[0], x[1]))
    for idx_nm, c, nm, info in results:
        if info:
            inst = f"{info['inst_pct']:.2f}%" if info["inst_pct"] is not None else "N/A"
            indiv = f"{info['indiv_pct']:.2f}%" if info["indiv_pct"] is not None else "N/A"
            flag = " [高机构控盘]" if (info["inst_pct"] or 0) >= 60.0 else ""
            print(f"  {idx_nm:10s} | {c} {nm:16s} | 报告期={info['report_date']} | 机构={inst:>7s} 个人={indiv:>7s}{flag}", flush=True)
        else:
            print(f"  {idx_nm:10s} | {c} {nm:16s} | 查询失败/暂无数据", flush=True)
    print("\n审计完成（如需调整注册表，请人工核对定期报告前十大持有人后再修改 config/dragon_etf_registry.json）。", flush=True)
    return 0

def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="多指数龙队穿透率离线回补/日更/审计工具")
    ap.add_argument("--backfill", action="store_true", help="3年历史回补并生成 dragon_penetration_latest.json")
    ap.add_argument("--update-today", action="store_true", help="按双交易所官档增量日更（未放数不造假）")
    ap.add_argument("--audit-holdings", action="store_true", help="批量审计东财 cyrjg 机构占比（不改注册表）")
    ap.add_argument("--ws", default=None, help="工作区根目录（默认读 PANEL_V2_WS 或自动识别）")
    ap.add_argument("--data-dir", default=None, help="数据目录（默认读 PANEL_V2_DATA_DIR 或 <ws>/data）")
    ap.add_argument("--out-dir", default=None, help="产物输出目录（默认读 PANEL_V2_OUT_DIR/intraday 或 <data-dir>/panel_v2/intraday）")
    ap.add_argument("--date", default=None, help="指定日期 YYYY-MM-DD（仅 --update-today 使用）")
    ap.add_argument("--wait-retry", action="store_true", help="应对 21:45–22:50 放数窗口：未放数时自动间隔 10 分钟最多重试 4 次")
    ap.add_argument("--retry-interval", type=int, default=600, help="--wait-retry 重试间隔秒数（默认 600）")
    ap.add_argument("--max-retries", type=int, default=4, help="--wait-retry 最大重试次数（默认 4）")
    ap.add_argument("--start", default=DEFAULT_START_DATE, help="回补起始日期（默认 2023-12-01）")
    ap.add_argument("--end", default=None, help="回补截止日期（默认最新可用交易日）")
    ap.add_argument("--force-prices", action="store_true", help="强制刷新 eltdx 价格缓存")
    args = ap.parse_args(argv)
    configure_paths(ws_dir=args.ws, data_dir=args.data_dir, out_dir=args.out_dir)
    if args.audit_holdings:
        return run_audit_holdings()
    if args.update_today:
        return run_update_today(args.date, wait_retry=args.wait_retry, retry_interval=args.retry_interval, max_retries=args.max_retries)
    if args.backfill:
        build_artifact(start_date=args.start, end_date=args.end, force_prices=args.force_prices)
        return 0
    ap.print_help()
    return 1

if __name__ == "__main__":
    raise SystemExit(main())
