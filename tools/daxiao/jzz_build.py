# -*- coding: utf-8 -*-
"""大霄观测 · 产物生成脚本（收盘链 `daxiao_obs` 步骤），落 `daxiao_<date>.json` + `daxiao_latest.json`。"""
from __future__ import annotations

import argparse, gzip, json, math, os, sqlite3, ssl, statistics, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

PROJECT = Path(__file__).resolve().parents[2]
WS = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else PROJECT.parents[1]
DB_PATH = WS / "data" / "track_pool.db"
OUT_DIR = (Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_OUT_DIR") else (WS / "data" / "panel_v2")) / "daxiao"
HTTP_CACHE_DIR = OUT_DIR / "cache" / "http"

sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app.plugins.daxiao import calc  # noqa: E402
import eltdx_data as ed  # noqa: E402
import jzz_macro  # noqa: E402

_CHROME_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
UA_EM = {"User-Agent": _CHROME_UA, "Referer": "https://quote.eastmoney.com/", "Accept": "*/*"}
UA_CS = {"User-Agent": _CHROME_UA, "Referer": "https://www.csindex.com.cn/"}
UA_DJ = {"User-Agent": _CHROME_UA, "Referer": "https://danjuanfunds.com/", "Accept": "application/json, text/plain, */*"}
_UA_QQ = {"User-Agent": _CHROME_UA, "Referer": "https://gu.qq.com/"}
INDEX_DEFS: Tuple[Tuple[str, str, str, str, Optional[str]], ...] = (
    ("000001", "上证综指", "宽基", "csi", None), ("399001", "深证成指", "宽基", "sz_dj", "SZ399001"),
    ("399006", "创业板指", "双创", "sz_dj", "SZ399006"), ("000688", "科创50", "双创", "csi", None),
    ("931643", "科创创业50", "双创", "csi", None), ("000016", "上证50", "宽基", "csi", None),
    ("000300", "沪深300", "宽基", "csi", None), ("399330", "深证100", "宽基", "sz_dj", "SZ399330"),
    ("000905", "中证500", "宽基", "csi", None), ("000852", "中证1000", "宽基", "csi", None),
    ("932000", "中证2000", "宽基", "csi", None), ("000985", "中证全指", "宽基", "csi", None),
    ("899050", "北证50", "双创", "csi", None), ("000922", "中证红利", "风格", "csi", None),
)
INDICES: Tuple[Tuple[str, str], ...] = tuple((c, n) for c, n, _, _, _ in INDEX_DEFS)
GDP_RATIO = {"上证综指": 55.0, "深证成指": 34.0, "上证50": 48.0, "沪深300": 50.0, "中证500": 25.0, "中证1000": 18.0, "中证全指": 75.0}
NEAR_MONTH_INDICES = {"000001", "000985", "899050"}
BENCHMARK_CODES = ("300750", "600000", "600036", "600519", "601318", "601857", "601899", "000001", "000002", "002415")
DEFAULT_INTERVAL, MAX_SCORE_POOL, ELT_BUDGET_S, DISABLE_HTTP_CACHE = 0.5, 80, 960, False
_DOMESTIC_DIRECT_HOSTS = ("csindex.com.cn", "danjuanfunds.com", "eastmoney.com", "gtimg.cn", "stats.gov.cn")
atomic_write_json = jzz_macro._atomic_write_json

def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)

def _r(v: Optional[float], n: int = 2) -> Optional[float]:
    return None if v is None else round(v, n)

def _iso8(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"

def _prev_yr(rq: str) -> str:
    return f"{int(rq[:4]) - 1}-{rq[5:]}"

def _ts_iso(ts: Any) -> str:
    return datetime.utcfromtimestamp(float(ts) / 1000.0 + 8 * 3600).strftime("%Y-%m-%d")

def _ro_conn() -> sqlite3.Connection:
    return sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)

def _shares(local: Dict[str, Any], ts: str) -> Optional[float]:
    return local["shares"].get(ts)

def is_st(name: str) -> bool:
    return ("ST" in (name or "").upper()) or ("退" in (name or ""))

def _prefer_direct(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in _DOMESTIC_DIRECT_HOSTS)

def http_get(url: str, headers: Dict[str, str], timeout: float = 30.0, retries: int = 3) -> bytes:
    last, ctx = None, ssl._create_unverified_context()
    direct_op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx))
    sys_op = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))
    direct = _prefer_direct(url)
    for attempt in range(retries + 1):
        op = direct_op if (direct and (attempt < retries or retries == 0)) else sys_op
        try:
            with op.open(urllib.request.Request(url, headers=headers), timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < retries:
                time.sleep(1.2 * (attempt + 1) + (2.0 if getattr(exc, "code", None) in (429, 502, 503, 504) else 0.0))
    raise RuntimeError(f"{url.split('?')[0]} 失败：{type(last).__name__}: {last}")

def http_json(url: str, headers: Dict[str, str], timeout: float = 30.0, retries: int = 2) -> Any:
    raw = http_get(url, headers, timeout=timeout, retries=retries)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        if raw[:2] == b"\x1f\x8b":
            return json.loads(gzip.decompress(raw))
        raise

def write_outputs(artifact: Dict[str, Any], run_date8: str, keep: int) -> Path:
    latest = OUT_DIR / "daxiao_latest.json"
    for p in (OUT_DIR / "hist" / f"daxiao_{run_date8}.json", latest, OUT_DIR / "latest.json"):
        atomic_write_json(p, artifact)
    for old in sorted((OUT_DIR / "hist").glob("daxiao_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[keep:]:
        try:
            old.unlink()
        except OSError:
            pass
    log("7/7 已写入 %s（%.1f KB，耗时 %.1fs）" % (latest, latest.stat().st_size / 1024, artifact["duration_s"]))
    return latest

def _read_cache_json(path: Path, max_age_s: Optional[float] = None) -> Optional[Any]:
    if not path.is_file():
        return None
    try:
        if max_age_s is not None and time.time() - path.stat().st_mtime >= max_age_s:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

def cached_json(key: str, url: str, headers: Dict[str, str], max_age_s: float = 6 * 3600,
                force: bool = False, timeout: float = 30.0, retries: int = 2) -> Any:
    path = HTTP_CACHE_DIR / f"{key}.json"
    if not (DISABLE_HTTP_CACHE or force) and (cached := _read_cache_json(path, max_age_s)) is not None:
        return cached
    doc = http_json(url, headers, timeout=timeout, retries=retries)
    atomic_write_json(path, doc)
    return doc

def _load_latest_http_cache(prefix: str) -> Tuple[Optional[Any], Optional[str]]:
    if not HTTP_CACHE_DIR.is_dir():
        return None, None
    for p in sorted(HTTP_CACHE_DIR.glob(prefix + "*.json"), key=lambda p: (p.name, p.stat().st_mtime), reverse=True):
        if p.stat().st_size > 2 and (doc := _read_cache_json(p)):
            tag = p.stem[len(prefix):] if p.stem.startswith(prefix) else ""
            return doc, (tag[:8] if len(tag) >= 8 and tag[:8].isdigit() else None)
    return None, None

def _em_kline_url(secid: str, lmt: int) -> str:
    qs = {"secid": secid, "ut": "fa5fd1943c7b386f172d6893dbfba10b", "fields1": "f1,f2,f3,f4,f5,f6",
          "fields2": "f51,f52,f53,f54,f55,f56,f57,f58", "klt": "101", "fqt": "1", "end": "20500101", "lmt": str(lmt)}
    return "http://push2his.eastmoney.com/api/qt/stock/kline/get?" + urllib.parse.urlencode(qs)

def _fetch_eltdx_index_kline(symbol: str, min_bars: int = 200) -> Optional[Dict[str, Any]]:
    try:
        import eltdx  # noqa: PLC0415
        ser = eltdx.Client().bars.get(symbol, period="day", all_pages=True, page_size=800)
        bars = [b for b in (getattr(ser, "bars", None) or getattr(ser, "items", None) or [])
                if getattr(b, "time", None) is not None and getattr(b, "close", None) is not None]
        if len(bars) >= min_bars:
            return {"dates": [b.time.strftime("%Y-%m-%d") if hasattr(b.time, "strftime") else str(b.time)[:10] for b in bars],
                    "closes": [float(b.close) for b in bars],
                    "amounts": [float(amt) if (amt := getattr(b, "amount", None)) is not None else 0.0 for b in bars], "source": "eltdx"}
    except Exception as exc:  # noqa: BLE001
        log(f"  eltdx 指数日线 {symbol} 失败（转备用源）：{exc}")
    return None

def _fetch_tencent_index_kline(symbol: str, count: int = 800) -> Optional[Dict[str, Any]]:
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{count},qfq"
    try:
        item = ((http_json(url, _UA_QQ, timeout=15.0, retries=1) or {}).get("data") or {}).get(symbol) or {}
        rows = [r for r in (item.get("qfqday") or item.get("day") or []) if isinstance(r, list) and len(r) >= 3]
        if rows:
            return {"dates": [str(r[0])[:10] for r in rows], "closes": [float(r[2]) for r in rows], "source": "tencent"}
    except Exception as exc:  # noqa: BLE001
        log(f"  腾讯指数日线 {symbol} 失败：{exc}")
    return None

def _parse_em_klines(doc: Any) -> Tuple[List[str], List[float], List[float], str]:
    data = (doc or {}).get("data") or {}
    rows = [p for line in (data.get("klines") or []) if len(p := line.split(",")) >= 7]
    return [p[0] for p in rows], [float(p[2]) for p in rows], [float(p[6]) for p in rows], (data.get("name") or "沪深300")

def fetch_hs300() -> Dict[str, Any]:
    end = datetime.now().strftime("%Y%m%d")
    eltdx_cache = HTTP_CACHE_DIR / f"hs300_eltdx_{end}.json"
    if not DISABLE_HTTP_CACHE and (cached := _read_cache_json(eltdx_cache, 600)) and len(cached.get("dates") or []) >= 800:
        return cached
    if res := _fetch_eltdx_index_kline("sh000300", min_bars=800):
        out = {"name": "沪深300", **res}
        atomic_write_json(eltdx_cache, out)
        return out
    try:
        dates, closes, amounts, name = _parse_em_klines(cached_json(f"hs300_{end}", _em_kline_url("1.000300", 8000), UA_EM, max_age_s=600))
        if len(dates) >= 800:
            return {"name": name, "dates": dates, "closes": closes, "amounts": amounts, "source": "eastmoney"}
    except Exception as exc:  # noqa: BLE001
        log(f"  东财沪深300日线失败（尝试缓存兜底）：{exc}")
    for prefix in ("hs300_eltdx_", "hs300_"):
        doc, tag = _load_latest_http_cache(prefix)
        if not doc:
            continue
        if prefix == "hs300_eltdx_" and len(doc.get("dates") or []) >= 800:
            log(f"  沪深300日线回退至 {tag or '历史'} eltdx 缓存")
            return doc
        dates, closes, amounts, name = _parse_em_klines(doc)
        if len(dates) >= 800:
            log(f"  沪深300日线回退至 {tag or '历史'} 东财缓存")
            return {"name": name, "dates": dates, "closes": closes, "amounts": amounts, "source": "cache"}
    raise RuntimeError("沪深300日线不可用（eltdx、东财及本地缓存均失败）")

def _parse_csi_doc(code: str, doc: Any) -> Dict[str, Any]:
    dates, closes, pe_pairs = [], [], []
    for r in (doc or {}).get("data") or []:
        d = str(r.get("tradeDate") or "")
        if not (d := _iso8(d) if len(d) == 8 and d.isdigit() else d):
            continue
        dates.append(d)
        closes.append(None if r.get("close") is None else float(r["close"]))
        if r.get("peg") is not None:
            try: pe_pairs.append((d, float(r["peg"])))
            except (TypeError, ValueError): pass
    if not dates:
        raise RuntimeError(f"中证 {code} 返回空序列")
    return {"code": code, "dates": dates, "closes": closes, "pe": pe_pairs}

def fetch_csi(code: str, start: str = "20120101", force: bool = False, timeout: float = 30.0, retries: int = 2) -> Dict[str, Any]:
    end = datetime.now().strftime("%Y%m%d")
    url = f"https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode={code}&startDate={start}&endDate={end}"
    return _parse_csi_doc(code, cached_json(f"csi_{code}_{end}", url, UA_CS, max_age_s=600, force=force, timeout=timeout, retries=retries))

def _fetch_csi_cached_fallback(code: str) -> Optional[Dict[str, Any]]:
    doc, _ = _load_latest_http_cache(f"csi_{code}_")
    try: return {**_parse_csi_doc(code, doc), "stale_cache": True} if doc else None
    except RuntimeError: return None

def _parse_dj_pe_doc(pdoc: Any) -> Dict[str, float]:
    return {_ts_iso(r["ts"]): float(r["pe"]) for r in ((pdoc or {}).get("data") or {}).get("index_eva_pe_growths") or []
            if r.get("ts") is not None and r.get("pe") is not None}

def _cached_or_stale(key: str, url: str, headers: Dict[str, str], max_age_s: float, force: bool,
                     timeout: float, retries: int, prefix: str, err_label: str) -> Tuple[Any, bool]:
    try:
        return cached_json(key, url, headers, max_age_s=max_age_s, force=force, timeout=timeout, retries=retries), False
    except Exception as exc:  # noqa: BLE001
        doc, _ = _load_latest_http_cache(prefix)
        if not doc:
            raise RuntimeError(f"{err_label}：{exc}") from exc
        return doc, True

def fetch_sz_index(code: str, dj_code: str, force: bool = False, timeout: float = 30.0, retries: int = 2) -> Dict[str, Any]:
    end, stale = datetime.now().strftime("%Y%m%d"), False
    if ek := _fetch_eltdx_index_kline("sz" + code, min_bars=120):
        dates, closes = ek["dates"][-2500:], [float(x) for x in ek["closes"][-2500:]]
    elif tk := _fetch_tencent_index_kline("sz" + code, count=800):
        dates, closes = tk["dates"], [float(x) for x in tk["closes"]]
    else:
        kdoc, stale = _cached_or_stale(f"idx_kline_{code}_{end}", _em_kline_url("0." + code, 2500), UA_EM, 600,
                                       force, timeout, retries, f"idx_kline_{code}_", f"深市指数 {code} 日线空")
        pairs = [p for line in (((kdoc or {}).get("data") or {}).get("klines") or []) if len(p := line.split(",")) >= 3]
        dates, closes = [p[0] for p in pairs], [float(p[2]) for p in pairs]
    if not dates:
        raise RuntimeError(f"深市指数 {code} 日线空")
    pdoc, pe_stale = _cached_or_stale(f"dj_pe_{dj_code}_{end}", f"https://danjuanfunds.com/djapi/index_eva/pe_history/{dj_code}?day=all",
                                      UA_DJ, 3600, force, timeout, retries, f"dj_pe_{dj_code}_", f"蛋卷 PE {dj_code} 失败且无本地缓存")
    stale = stale or pe_stale
    pe_map = _parse_dj_pe_doc(pdoc)
    try:
        dj_list = cached_json(f"dj_eva_list_{end}", "https://danjuanfunds.com/djapi/index_eva/dj", UA_DJ, max_age_s=1800, force=force, timeout=timeout, retries=1)
        for it in ((dj_list or {}).get("data") or {}).get("items") or []:
            if it.get("index_code") == dj_code and it.get("pe"):
                dt = _ts_iso(it["ts"]) if it.get("ts") else dates[-1]
                pe_map[dates[-1] if dt >= dates[-1] else dt] = float(it["pe"])
                break
    except Exception:  # noqa: BLE001
        pass
    out: Dict[str, Any] = {"code": code, "dates": dates, "closes": closes, "pe": sorted((d, v) for d, v in pe_map.items() if v > 0)}
    return {**out, "stale_cache": True} if stale else out

def fetch_all_indices(target_iso: str, target_trade: bool, attempts: int = 1, no_cache: bool = False,
                      retry_wait_s: float = 60.0, rescue_wait_s: float = 2.5) -> Dict[str, Dict[str, Any]]:
    csi: Dict[str, Dict[str, Any]] = {}
    def _one(item, force: bool, timeout: float = 30.0, retries: int = 2) -> Dict[str, Any]:
        c, _, _, src, dj = item
        return fetch_sz_index(c, dj, force=force, timeout=timeout, retries=retries) if (src == "sz_dj" and dj) else fetch_csi(c, force=force, timeout=timeout, retries=retries)
    for attempt in range(1, max(1, attempts) + 1):
        if attempt > 1:
            log(f"     中证当日未发布，{retry_wait_s:.0f}s 后重试（{attempt}/{attempts}）")
            time.sleep(retry_wait_s)
        failed = []
        for item in INDEX_DEFS:
            code, name, cat, _, _ = item
            ex = csi.get(code)
            if attempt > 1 and ex and not ex.get("stale_cache") and ex.get("pe") and ex["pe"][-1][0] == target_iso:
                continue
            try:
                csi[code] = _one(item, force=(attempt > 1 or no_cache))
                log(f"     {code} {name}({cat})  {len(csi[code]['dates'])} 行 / PE {len(csi[code]['pe'])} 个 / 末 {csi[code]['pe'][-1][0] if csi[code]['pe'] else '—'}{' [缓存]' if csi[code].get('stale_cache') else ''}")
            except RuntimeError as exc:
                log(f"     {code} {name} 失败（纳入补捞队列）：{exc}")
                failed.append(item)
            time.sleep(0.25)
        if failed:
            log(f"     补捞本轮失败的 {len(failed)} 只指数（冷却 {rescue_wait_s:.1f}s）")
            time.sleep(rescue_wait_s)
            for item in failed:
                code, name, cat, src, _ = item
                try:
                    csi[code] = _one(item, force=True, timeout=35.0, retries=3)
                    log(f"     [补捞成功] {code} {name}({cat})  末 {csi[code]['pe'][-1][0] if csi[code]['pe'] else '—'}")
                except RuntimeError as exc:
                    if (fb := (_fetch_csi_cached_fallback(code) if src != "sz_dj" else None)) and code not in csi:
                        csi[code] = fb
                        log(f"     [缓存兜底] {code} {name}({cat})  实时失败，暂沿用 {fb['pe'][-1][0] if fb.get('pe') else '—'} 缓存")
                    else:
                        log(f"     [补捞失败] {code} {name}：{exc}")
                time.sleep(0.6)
        last_pe = csi["000300"]["pe"][-1][0] if csi.get("000300", {}).get("pe") else None
        if last_pe == target_iso or not target_trade:
            log(f"     中证 000300 末日 {last_pe} = 目标交易日" if last_pe == target_iso else "     目标日无沪深300日线（非交易日），不重试")
            break
        log(f"     中证 000300 末日 {last_pe} ≠ 目标 {target_iso}（第 {attempt}/{attempts} 次）")
    return csi

def ts_to_tencent(ts_code: str) -> Optional[str]:
    code, _, exch = ts_code.partition(".")
    prefix = {"SH": "sh", "SZ": "sz", "BJ": "bj"}.get(exch.upper())
    return (prefix + code) if prefix else None

def _f(v: Any) -> Optional[float]:
    if v in (None, "", "-"): return None
    try: return float(v)
    except (TypeError, ValueError): return None

def _fmt_quote_time(s: str) -> Optional[str]:
    s = (s or "").strip()
    return f"{s[:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}" if len(s) >= 14 else None

def fetch_tencent(ts_codes: Sequence[str], batch: int = 60) -> Dict[str, Dict[str, Any]]:
    out, codes = {}, [c for c in ts_codes if ts_to_tencent(c)]
    total = math.ceil(len(codes) / batch)
    for i in range(0, len(codes), batch):
        chunk = codes[i:i + batch]
        try:
            raw = http_get("https://qt.gtimg.cn/q=" + ",".join(ts_to_tencent(c) for c in chunk), _UA_QQ, timeout=20)
        except RuntimeError as exc:
            log(f"  腾讯行情批次 {i // batch + 1}/{total} 失败：{exc}")
            time.sleep(0.4)
            continue
        by_qq = {ts_to_tencent(c): c for c in chunk}
        for line in raw.decode("gbk", "replace").strip().split(";"):
            if '="' not in line:
                continue
            head, _, val = line.strip().partition('="')
            ts_code, p = by_qq.get(head.replace("v_", "").strip()), val.rstrip('"').split("~")
            if ts_code and len(p) >= 62:
                out[ts_code] = {
                    "ts_code": ts_code, "name": p[1], "code6": p[2], "price": _f(p[3]), "prev_close": _f(p[4]),
                    "quote_time": _fmt_quote_time(p[30]), "quote_date8": (p[30] or "")[:8], "chg": _f(p[32]), "low": _f(p[34]),
                    "pe": _f(p[39]), "pe_dyn": _f(p[52]), "pe_static": _f(p[53]),
                    "float_mcap": _f(p[44]), "mcap": _f(p[45]), "pb": _f(p[46]), "kind": p[61],
                }
        time.sleep(0.15)
    return out

def load_local_db() -> Dict[str, Any]:
    if not DB_PATH.is_file():
        raise RuntimeError(f"本地库不存在：{DB_PATH}")
    conn = _ro_conn()
    try:
        extra = {ts: {"trade_date": td, "div_yield": div, "static_pe_ttm": spe, "block_code": blk, "chg_ytd": ytd}
                 for ts, td, div, spe, blk, ytd in conn.execute("select ts_code, trade_date, div_yield, static_pe_ttm, block_code, chg_ytd from fundamental_extra")}
        fund_latest, fund_hist = {}, {}
        for ts, rd, roe, ng, rg, gm in conn.execute("select ts_code, report_date, roe, net_growth, rev_growth, gross_margin from fundamental order by report_date"):
            row = {"report_date": rd, "roe": roe, "net_growth": ng, "rev_growth": rg, "gross_margin": gm}
            fund_latest[ts] = row
            fund_hist.setdefault(ts, []).append(row)
        first_date = dict(conn.execute("select ts_code, min(trade_date) from kline group by ts_code"))
        shares = dict(conn.execute("select ts_code, total_shares from float_anchor"))
    finally:
        conn.close()
    div_dates = [v["trade_date"] for v in extra.values() if v.get("trade_date")]
    return {"extra": extra, "fund_latest": fund_latest, "fund_hist": fund_hist,
            "first_date": first_date, "shares": shares, "div_as_of": max(div_dates) if div_dates else None}

def market_of(code6: str) -> str:
    return next((lbl for pfxs, lbl in ((("600", "601", "603", "605"), "沪市主板"), (("688", "689"), "科创板"),
                 (("300", "301", "302"), "创业板"), (("000", "001", "002", "003"), "深市主板"), (("4", "8", "92"), "北交所"))
                 if code6.startswith(pfxs)), "其他")

def days_between(d8: str, d8b: str) -> int:
    try: return (datetime.strptime(d8b[:8], "%Y%m%d") - datetime.strptime(d8[:8], "%Y%m%d")).days
    except (TypeError, ValueError): return 0

def build_branch1(bars: Dict[str, Any], csi_300: Dict[str, Any]) -> Dict[str, Any]:
    b1 = calc.build_branch1(bars["dates"], bars["closes"], bars["amounts"], csi_300["pe"])
    pe_last, (zone, act) = (csi_300["pe"][-1][0] if csi_300.get("pe") else None), calc.zone_of(b1["temp"])
    b1.update({
        "index_name": bars["name"], "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "zone": zone, "act": act, "pe_as_of": pe_last,
        "pe_stale": bool(pe_last and b1.get("as_of") and pe_last != b1["as_of"]),
        "pe_gap_days": days_between((pe_last or "").replace("-", ""), (b1.get("as_of") or "").replace("-", "")),
        "method": "价格位置 30% + 均线偏离 20% + 中期动量 15% + 估值位置 25% + 成交热度 10%；每项 0–100 加权求和",
        "valuation_window": "中证 index-perf 的 PE（peg 字段）自 2012-01-01 起",
        "notes": ["PE 分位窗口：中证口径 2012 起，原站为乐咕 2005 起，窗口不同分位不可直接对比。", "价格/均线/动量/成交额来自东财沪深300 日线（前复权）。"],
    })
    return b1

def build_branch2(csi: Dict[str, Dict[str, Any]], as_of: str, target: Optional[str] = None) -> Dict[str, Any]:
    rows = []
    for code, name, cat, src, _ in INDEX_DEFS:
        series = csi.get(code)
        if not series or not series.get("pe"):
            rows.append({"code": code, "name": name, "type": cat, "close": None, "chg_20d": None, "price_pct": None, "price_n": 0,
                         "pe": None, "pe_pct": None, "gdp": GDP_RATIO.get(name), "sig": {"cap": "持平", "hj": "不动", "sb": "不动", "emo": "中性"},
                         "temp": None, "zone": None, "act": None, "one": None, "pe_window": None, "pe_window_type": None, "pe_n": 0, "note": "指数估值序列不可用"})
            continue
        cv = [float(c) for c in (series.get("closes") or []) if c is not None]
        win_c = cv[-750:]
        lo_c, hi_c = (min(win_c), max(win_c)) if len(win_c) >= 20 else (0.0, 0.0)
        pe_vals = [p for _, p in series["pe"]]
        pe_now, start_d, pe_as_of = pe_vals[-1], series["pe"][0][0], series["pe"][-1][0]
        pct = calc.pct_rank(pe_vals, pe_now)
        wtype = "近1月" if len(pe_vals) < 60 else (f"{start_d[:4]}起" if start_d[:4].isdigit() else "全历史")
        cap, hj, sb, emo = calc.entry_signals_from_pct(pct)
        temp = calc.temp_of(pct, calc.EMO_MAP[emo], (calc.CAP_MAP[cap] + calc.CAP_MAP[hj] + calc.CAP_MAP[sb]) / 3.0)
        zone, act = calc.zone_of(temp)
        row: Dict[str, Any] = {
            "code": code, "name": name, "type": cat, "close": round(cv[-1], 2) if cv else None,
            "chg_20d": round((cv[-1] / cv[-21] - 1.0) * 100.0, 2) if len(cv) > 21 and cv[-21] else None,
            "price_pct": round((win_c[-1] - lo_c) / (hi_c - lo_c) * 100.0, 2) if hi_c > lo_c else None,
            "price_n": len(win_c), "pe": round(pe_now, 2), "pe_pct": _r(pct), "gdp": GDP_RATIO.get(name),
            "sig": {"cap": cap, "hj": hj, "sb": sb, "emo": emo}, "temp": temp, "zone": zone, "act": act, "one": calc.one_liner(temp),
            "pe_window": start_d, "pe_window_type": wtype, "pe_n": len(pe_vals), "pe_as_of": pe_as_of,
            "pe_source": "蛋卷估值" if src == "sz_dj" else "中证指数",
        }
        if series.get("stale_cache"):
            row.update(stale_cache=True, note=f"当日抓取超时，暂沿用 {pe_as_of or '历史'} 缓存")
        rows.append(row)
    pe300 = csi.get("000300", {}).get("pe") or []
    return {
        "as_of": as_of, "pe_as_of": pe300[-1][0] if pe300 else None,
        "source_note": (f"中证当日未发布（最新 {as_of}），不是本地抓取失败" if target and as_of != target else None), "rows": rows,
        "window_note": "覆盖宽基/双创/风格 14 只核心指数；点位位置为近 3 年（750 交易日）收盘价区间分位；PE 分位基于各自全量可用历史（中证 2012 起或指数发布以来，深市指数由蛋卷 10Y 估值历史+当期快照补齐）。",
        "signal_note": "定性信号由该指数自身 PE 分位自动派生（≤45 增持/入场/偏冷，≤65 持平/不动/中性，>65 减持/偏热）；默认只读自动展示，可切至沙盘试算模式手改。",
    }

def _pool_codes(universe: Dict[str, Dict[str, Any]], local: Dict[str, Any], b3_rows: List[Dict[str, Any]]) -> List[str]:
    by_code6 = {q["code6"]: ts for ts, q in universe.items() if q.get("code6")}
    pri_list = [by_code6[c6] for c6 in BENCHMARK_CODES if by_code6.get(c6) in universe]
    conn = _ro_conn()
    try:
        for sql in ("select ts_code from pool where status='active'", "select ts_code from holdings"):
            pri_list.extend(ts for (ts,) in conn.execute(sql) if ts in universe)
    finally:
        conn.close()
    pool = list(dict.fromkeys([r["ts_code"] for r in b3_rows if r.get("ts_code") in universe] + pri_list))
    if len(pool) > MAX_SCORE_POOL:
        pri = set(pri_list)
        rest = sorted([ts for ts in pool if ts not in pri], key=lambda ts: -(universe[ts].get("mcap") or 0))
        pool = [ts for ts in pool if ts in pri] + rest[:max(0, MAX_SCORE_POOL - len(pri))]
    return pool

def _cache_fresh(cache: ed.EltCache, code6: str, interface: str, days: int = 7) -> bool:
    last = cache.last_ok(code6, interface)
    try: return bool(last) and (datetime.now() - datetime.strptime(last[:10], "%Y-%m-%d")).days < days
    except ValueError: return False

def _dispatch_eltdx(cache: ed.EltCache, client: ed.EltClient, ts: str, code6: str, iface: str,
                    run_date: str, now: str, full: bool = False) -> Tuple[bool, Optional[int]]:
    nh_out: Optional[int] = None
    try:
        if iface in ("pepb_0", "pepb_1"):
            ind = iface[-1]
            rows = ([v for _, v in sorted({r[0]: r for pg in (1, 2) for r in client.pepb(ts, ind, page=pg)}.items())]
                    if full else client.pepb(ts, ind))
            if not rows: raise RuntimeError("empty")
            cache.put_pepb(code6, ind, rows, now, replace=full)
        elif iface == "dividend":
            cache.put_dividend(code6, client.dividend(ts), now)
        elif iface.startswith("fin_"):
            rows, nh_out = client.finance(ts, iface[4:])
            cache.put_finance(code6, iface[4:], rows, nh_out, now)
        elif iface == "bank":
            if not (m := client.bank_metrics(ts)): raise RuntimeError("empty")
            cache.put_bank(code6, m.get("rq") or run_date, m, now)
        cache.log(code6, iface, run_date, True)
        return True, nh_out
    except Exception as exc:  # noqa: BLE001
        cache.log(code6, iface, run_date, False, f"{type(exc).__name__}: {exc}")
        return False, nh_out

def ensure_eltdx(cache: ed.EltCache, client: ed.EltClient, pe_codes: List[str], pool: List[str],
                 run_date: str, args, deadline: float, force_full: bool = False) -> Dict[str, Any]:
    now, ok, fail, stopped = datetime.now().strftime("%Y-%m-%d %H:%M:%S"), 0, 0, False
    def _run(ts: str, c6: str, iface: str, full: bool = False) -> Optional[int]:
        nonlocal ok, fail
        res, nh_new = _dispatch_eltdx(cache, client, ts, c6, iface, run_date, now, full=full)
        ok, fail = ok + res, fail + (not res)
        return nh_new
    for idx, ts in enumerate(pe_codes, 1):
        if time.monotonic() > deadline:
            stopped = True
            break
        c6 = ts.split(".")[0]
        if idx == 1 or idx % 20 == 0:
            log(f"  PE/PB {idx}/{len(pe_codes)} {c6}")
        for ind, key in (("0", "pepb_0"), ("1", "pepb_1")):
            if force_full or not (cache.fetched_today(c6, key, run_date) and cache.get_pepb(c6, ind)):
                _run(ts, c6, key, full=force_full)
    for idx, ts in enumerate(pool, 1):
        if time.monotonic() > deadline:
            stopped = True
            break
        c6 = ts.split(".")[0]
        if idx == 1 or idx % 10 == 0:
            log(f"  财报/分红 {idx}/{len(pool)} {c6}")
        if force_full or not _cache_fresh(cache, c6, "dividend", 7) or not cache.get_dividend(c6):
            _run(ts, c6, "dividend")
        nh = 0
        for rt in ("zcfzb", "lyb", "xjllb"):
            key, cached = "fin_" + rt, cache.get_finance(c6, rt)
            if not force_full and _cache_fresh(cache, c6, key, 7) and cached:
                nh = cached[0][2]
                continue
            if (nh_new := _run(ts, c6, key)) is not None:
                nh = nh_new
        if nh == 1 and (force_full or not _cache_fresh(cache, c6, "bank", 7) or not cache.get_bank(c6)):
            _run(ts, c6, "bank")
    return {"ok": ok, "fail": fail, "stopped": stopped, "full": force_full}

def ensure_dividends(cache: ed.EltCache, client: ed.EltClient, ts_list: List[str],
                     run_date: str, args, deadline: float) -> Dict[str, Any]:
    now, ok, fail, stopped = datetime.now().strftime("%Y-%m-%d %H:%M:%S"), 0, 0, False
    for idx, ts in enumerate(ts_list, 1):
        if time.monotonic() >= deadline:
            stopped = True
            break
        code6 = ts.split(".")[0]
        if idx == 1 or idx % 50 == 0:
            log(f"  分支三分红 {idx}/{len(ts_list)} {code6}")
        if not args.full and _cache_fresh(cache, code6, "dividend", 7) and cache.get_dividend(code6):
            continue
        res, _ = _dispatch_eltdx(cache, client, ts, code6, "dividend", run_date, now)
        ok, fail = ok + res, fail + (not res)
    return {"ok": ok, "fail": fail, "stopped": stopped, "total": len(ts_list)}

def retry_failed(cache: ed.EltCache, client: ed.EltClient, universe: Dict[str, Dict[str, Any]], run_date: str) -> Dict[str, Any]:
    ts_by_code6 = {q["code6"]: ts for ts, q in universe.items() if q.get("code6")}
    fails, now, ok, fail = cache.failed_today(run_date), datetime.now().strftime("%Y-%m-%d %H:%M:%S"), 0, 0
    for code6, iface in fails:
        if (ts := ts_by_code6.get(code6)) and (iface in ("pepb_0", "pepb_1", "dividend", "bank") or iface.startswith("fin_")):
            res, _ = _dispatch_eltdx(cache, client, ts, code6, iface, run_date, now, full=True)
            ok, fail = ok + res, fail + (not res)
    return {"ok": ok, "fail": fail, "total": len(fails)}

def _win5_pct(rows: List[Tuple[str, float, Optional[float]]], now_val: Optional[float]) -> Tuple[float, str, int, Optional[float]]:
    last = rows[-1][0]
    cut = (datetime.strptime(last, "%Y-%m-%d") - timedelta(days=365 * 5)).strftime("%Y-%m-%d")
    win = [v for d, v, _ in rows if d >= cut]
    cur = now_val if (now_val is not None and now_val > 0) else rows[-1][1]
    return cur, last, len(win), (sum(1 for v in win if v <= cur) / len(win) * 100 if len(win) >= 250 else None)

def _pepb_stats(cache: ed.EltCache, code6: str, pe_now: Optional[float] = None, pb_now: Optional[float] = None) -> Dict[str, Any]:
    pe, pb = cache.get_pepb(code6, "0"), cache.get_pepb(code6, "1")
    out: Dict[str, Any] = {"pe": None, "pb": None, "pe_pct": None, "pb_pct": None, "pe_n": 0, "pb_n": 0, "pe_as_of": None,
                           "pb_as_of": None, "min_pb": None, "min_pb_date": None, "min_pb_price": None, "pb_ratio": None, "min_pb_window": "10Y"}
    if pe:
        cur, last, n, pct = _win5_pct(pe, pe_now)
        out.update(pe=cur, pe_as_of=last, pe_n=n, pe_pct=pct)
    if pb:
        cur, last, n, pct = _win5_pct(pb, pb_now)
        lo = min(pb, key=lambda x: x[1])
        out.update(pb=cur, pb_as_of=last, pb_n=n, pb_pct=pct, min_pb=lo[1], min_pb_date=lo[0],
                   min_pb_price=lo[2], pb_ratio=(cur / lo[1] if lo[1] else None))
    return out

def _qfq_low(conn: sqlite3.Connection, ts_code: str, bars: int = 250) -> Optional[float]:
    rows = conn.execute("select k.low, f.qfq_scale, f.qfq_offset from kline k left join factor f on f.ts_code=k.ts_code and f.trade_date=k.trade_date where k.ts_code=? order by k.trade_date desc limit ?", (ts_code, bars)).fetchall()
    vals = [low * scale + (off or 0.0) if scale is not None else low for low, scale, off in rows if low is not None]
    return min(vals) if vals else None

def _low_pct(conn: sqlite3.Connection, q: Dict[str, Any], quote_date8: str) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    low, price, today_low = _qfq_low(conn, q["ts_code"]), q.get("price"), q.get("low")
    if q.get("quote_date8") != quote_date8 or not price or price <= 0 or today_low is None or today_low <= 0 or low is None:
        return low, price, None
    low = min(low, today_low)
    return low, price, (price / low - 1.0) * 100.0

def _ttm_dps(div_rows: List[Dict[str, Any]], quote_date: str) -> Tuple[float, bool]:
    cut = (datetime.strptime(quote_date, "%Y-%m-%d") - timedelta(days=365)).strftime("%Y-%m-%d")
    dps_list = [dps for r in div_rows if (dps := ed.parse_dps(r.get("plan") or "")) and r.get("ex_date") and cut <= r["ex_date"] <= quote_date]
    return sum(dps_list), bool(dps_list)

def _ttm_yield(div_rows: List[Dict[str, Any]], price: Optional[float], quote_date: str) -> Optional[float]:
    dps, has = _ttm_dps(div_rows, quote_date) if (price and price > 0) else (0.0, False)
    return (dps / price * 100.0) if has else None

def _dividend_value(div_rows: List[Dict[str, Any]], price: Optional[float], parent_ttm: Optional[float],
                    shares: Optional[float], quote_date: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"yield": None, "years": None, "payout": None, "dps_ttm": None, "value": None}
    dps_ttm, has_ttm = _ttm_dps(div_rows, quote_date) if price else (0.0, False)
    if not has_ttm: return out
    out["dps_ttm"], out["yield"] = round(dps_ttm, 4), dps_ttm / price * 100.0
    years_set = {int(rq[:4]) for r in div_rows if (rq := r.get("rq") or "")[:4].isdigit() and ed.parse_dps(r.get("plan") or "")}
    if years_set:
        y, n = max(years_set), 0
        while y in years_set: n, y = n + 1, y - 1
        out["years"] = n
    eps_ttm = (parent_ttm / shares) if (parent_ttm and shares) else None
    if eps_ttm and eps_ttm > 0: out["payout"] = dps_ttm / eps_ttm * 100.0
    yield_s, years_s, p = min(100.0, out["yield"] / 5.0 * 100.0), min(100.0, (out["years"] or 0) / 10.0 * 100.0), out["payout"]
    payout_s = None if p is None else (100.0 if 30 <= p <= 70 else max(0.0, (p if p < 30 else 100.0 - p) / 30.0 * 100.0))
    out["value"] = round((0.5 * yield_s + 0.3 * years_s + (0.2 * payout_s if payout_s is not None else 0.0)) / (1.0 if payout_s is not None else 0.8), 2)
    return out

def _fin_rows(cache: ed.EltCache, code6: str, rt: str) -> Tuple[List[Tuple[str, Dict[str, Any]]], int]:
    rows = cache.get_finance(code6, rt)
    return [(rq, vals) for rq, vals, _ in rows], (rows[0][2] if rows else 0)

def _ttm_from(cache: ed.EltCache, code6: str, rt: str, key: str) -> Optional[float]:
    rows, _ = _fin_rows(cache, code6, rt)
    return ed._ttm(ed._series(rows, key), rows[-1][0]) if rows else None

def _band(v: Optional[float], full: float, zero: float, reverse: bool = False) -> Optional[float]:
    if v is None: return None
    if reverse: return 100.0 if v <= full else (0.0 if v >= zero else (zero - v) / (zero - full) * 100.0)
    return 100.0 if v >= full else (0.0 if v <= zero else (v - zero) / (full - zero) * 100.0)

def _weighted_bands(parts: Sequence[Tuple[Optional[float], float]]) -> Optional[float]:
    valid = [(s, w) for s, w in parts if s is not None]
    return round(sum(s * w for s, w in valid) / sum(w for _, w in valid), 2) if valid else None

def _fh_bank(bank: Optional[Dict[str, Any]]) -> Optional[float]:
    return None if not bank else _weighted_bands((
        (_band(bank.get("core_tier1"), 12.0, 6.0), 0.35), (_band(bank.get("capital"), 16.0, 8.0), 0.20),
        (_band(bank.get("npl"), 1.0, 3.0, reverse=True), 0.25), (_band(bank.get("coverage"), 300.0, 100.0), 0.20),
    ))

def _fh_general(cache: ed.EltCache, code6: str) -> Tuple[Optional[float], Dict[str, Any]]:
    bal, inc = _fin_rows(cache, code6, "zcfzb")[0], _fin_rows(cache, code6, "lyb")[0]
    if not bal or not inc: return None, {}
    b, i = bal[-1][1], inc[-1][1]
    assets, liab, profit, interest = b.get("T039"), b.get("T062"), i.get("T026"), i.get("T065")
    debt = (liab / assets * 100.0) if (assets and liab is not None) else None
    ib = ((b.get("T040") or 0) + (b.get("T054") or 0) + (b.get("T055") or 0)) / assets * 100.0 if assets else None
    cov = ((profit + interest) / interest) if (profit is not None and interest and interest > 0) else None
    score = _weighted_bands(((_band(debt, 30.0, 100.0, reverse=True), 0.40), (_band(ib, 5.0, 50.0, reverse=True), 0.35), (_band(cov, 10.0, 0.0), 0.25)))
    return (None, {"debt": debt, "ib": ib, "coverage": cov}) if score is None else (score, {"debt": _r(debt), "ib": _r(ib), "coverage": _r(cov)})

def _mine_risk(cache: ed.EltCache, code6: str, name: str, nh: int) -> Tuple[Optional[float], Dict[str, Any]]:
    bal, inc = _fin_rows(cache, code6, "zcfzb")[0], _fin_rows(cache, code6, "lyb")[0]
    if not bal: return None, {}
    b = bal[-1][1]
    goodwill, equity = (b.get("T109"), b.get("T099")) if nh == 1 else (b.get("T034"), b.get("T077"))
    gw = (goodwill / equity * 100.0) if (goodwill and equity) else None
    score = 100.0 - (25 if gw is not None and gw >= 50 else 15 if gw is not None and gw >= 30 else 5 if gw is not None and gw >= 10 else 0)
    imp = None
    if inc:
        ttm_imp, parent_ttm = ed._ttm(ed._series(inc, "T040"), inc[-1][0]), ed._ttm(ed._series(inc, "T051" if nh == 1 else "T030"), inc[-1][0])
        if ttm_imp is not None and parent_ttm and parent_ttm > 0:
            imp = ttm_imp / parent_ttm * 100.0
            score -= 15 if imp >= 50 else (8 if imp >= 20 else 0)
    return round(0.0 if is_st(name) else max(0.0, score), 2), {"goodwill": _r(gw), "impairment": _r(imp)}

def _pick_series(rows: List[Tuple[str, Dict[str, Any]]], primary: str, fallback: str, rq: str) -> Dict[str, Optional[float]]:
    s = ed._series(rows, primary)
    return ed._series(rows, fallback) if s.get(rq) is None else s

def _roe_ttm_at(c010_s: Dict[str, Optional[float]], eq_s: Dict[str, Optional[float]], rq: str) -> Optional[float]:
    v, e1, e0 = ed._ttm(c010_s, rq), eq_s.get(rq), eq_s.get(_prev_yr(rq))
    return (v / ((e1 + e0) / 2.0) * 100.0) if (v is not None and e1 and e0 and (e1 + e0) != 0) else None

def _sq_val(cum: Dict[str, Optional[float]], rq: str) -> Optional[float]:
    v = cum.get(rq)
    if v is None or rq[5:] == "03-31": return v
    prev_md = {"06-30": "03-31", "09-30": "06-30", "12-31": "09-30"}.get(rq[5:])
    vp = cum.get(f"{rq[:4]}-{prev_md}") if prev_md else None
    return None if vp is None else (v - vp)

def _pct_chg(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return (a / b - 1.0) * 100.0 if (a is not None and b is not None and b > 0) else None

def _roe_raw(cache: ed.EltCache, code6: str, nh: int) -> Dict[str, Any]:
    lyb, zcf = _fin_rows(cache, code6, "lyb")[0], _fin_rows(cache, code6, "zcfzb")[0]
    if not lyb or not zcf: return {"ttm": None, "avg5": None, "std5": None}
    latest = lyb[-1][0]
    eq = _pick_series(zcf, "T099" if nh == 1 else "T077", "T077" if nh == 1 else "T099", latest)
    roes = [v / e * 100.0 for yr in range(int(latest[:4]) - 1, int(latest[:4]) - 6, -1)
            if (v := ed._latest(lyb, "cT010", f"{yr}-12-31")) is not None and (e := eq.get(f"{yr}-12-31"))]
    return {"ttm": _r(_roe_ttm_at(ed._series(lyb, "cT010"), eq, latest)),
            "avg5": _r(sum(roes) / 5) if len(roes) == 5 else None, "std5": _r(statistics.pstdev(roes)) if len(roes) == 5 else None}

def _profit_raw(cache: ed.EltCache, code6: str, nh: int) -> Dict[str, Any]:
    lyb, xjl = _fin_rows(cache, code6, "lyb")[0], _fin_rows(cache, code6, "xjllb")[0]
    if not lyb or not xjl: return {"margin": None, "cash": None, "cv": None}
    latest, cum = lyb[-1][0], ed._series(lyb, "cT010")
    c010 = ed._ttm(cum, latest)
    rev = ed._ttm(_pick_series(lyb, "T008" if nh == 1 else "T035", "T008", latest), latest)
    ocf = ed._ttm(_pick_series(xjl, "T017", "T033", latest), latest)
    yoy = [a / b - 1.0 for rq in [r[0] for r in lyb if r[0] <= latest][-20:]
           if (a := _sq_val(cum, rq)) is not None and (b := _sq_val(cum, _prev_yr(rq))) not in (None, 0)]
    cv = (statistics.pstdev(yoy) / abs(statistics.mean(yoy))) if len(yoy) >= 2 and statistics.mean(yoy) else None
    return {"margin": _r(c010 / rev * 100.0 if c010 is not None and rev else None),
            "cash": _r(ocf / c010 if ocf is not None and c010 else None, 3), "cv": _r(cv)}

def _stability_raw(cache: ed.EltCache, code6: str, nh: int) -> Dict[str, Any]:
    rows = _fin_rows(cache, code6, "lyb")[0]
    vals = [r[1].get("T008" if nh == 1 else "T035") for r in [r for r in rows if r[0].endswith("-12-31")][-4:]]
    if len(vals) < 4 or any(v is None or v <= 0 for v in vals): return {"cagr": None, "cv": None}
    g = [vals[i] / vals[i - 1] - 1.0 for i in range(1, 4)]
    mean = sum(g) / 3.0
    return {"cagr": round((math.prod(1 + x for x in g) ** (1 / 3) - 1) * 100.0, 2),
            "cv": _r(statistics.pstdev(g) / abs(mean)) if abs(mean) > 1e-9 else None}

def _margin_raw(cache: ed.EltCache, code6: str, nh: int) -> Dict[str, Any]:
    lyb, zcf, xjl = _fin_rows(cache, code6, "lyb")[0], _fin_rows(cache, code6, "zcfzb")[0], _fin_rows(cache, code6, "xjllb")[0]
    out: Dict[str, Any] = {"kf_yoy": None, "rev_yoy": None, "ocf_yoy": None, "gmu_yoy": None, "roe_chg": None,
                           "broker": (nh == 2), "base_neg": False, "narrowing": False, "turn_pos": False, "period": None}
    if not lyb: return out
    rq, rq_prev = lyb[-1][0], _prev_yr(lyb[-1][0])
    out["period"], lyb_m, xjl_m = rq, dict(lyb), dict(xjl)
    if rq_prev not in lyb_m: return out
    rev_k = "T008" if (nh == 1 or lyb_m[rq].get("T035") is None) else "T035"
    gmu_k = "T051" if lyb_m[rq].get("T051") is not None else "T030"
    ocf_k = "T017" if xjl_m.get(rq, {}).get("T017") is not None else "T033"
    yoy_m = lambda m, k: _pct_chg(m.get(rq, {}).get(k), m.get(rq_prev, {}).get(k))
    sq_yoy = lambda k: _pct_chg(_sq_val(s := ed._series(lyb, k), rq), _sq_val(s, rq_prev))
    eq_s, c010_s = (_pick_series(zcf, "T099" if nh == 1 else "T077", "T077" if nh == 1 else "T099", rq), ed._series(lyb, "cT010")) if zcf else ({}, {})
    roe_now, roe_prev = (_roe_ttm_at(c010_s, eq_s, rq), _roe_ttm_at(c010_s, eq_s, rq_prev)) if zcf else (None, None)
    if nh == 2:
        kf_yoy = s if (s := sq_yoy("cT010")) is not None else yoy_m(lyb_m, "cT010")
        rev_yoy = s if (s := sq_yoy(rev_k)) is not None else yoy_m(lyb_m, rev_k)
        out.update(kf_yoy=_r(kf_yoy), gmu_yoy=_r(sq_yoy(gmu_k)), rev_yoy=_r(rev_yoy), roe_chg=_r(_pct_chg(roe_now, roe_prev)))
        return out
    kf_k = "cT010" if lyb_m[rq].get("cT010") is not None else gmu_k
    kf_now, kf_prev = lyb_m[rq].get(kf_k), lyb_m[rq_prev].get(kf_k)
    base_neg = bool(kf_prev is not None and kf_prev <= 0)
    turn_pos = bool(base_neg and kf_now is not None and kf_now > 0)
    narrowing = bool(base_neg and not turn_pos and kf_now is not None and kf_prev is not None and kf_now > kf_prev)
    out.update(kf_yoy=None if base_neg else _r(yoy_m(lyb_m, kf_k)), rev_yoy=_r(yoy_m(lyb_m, rev_k)),
               ocf_yoy=_r(yoy_m(xjl_m, ocf_k)) if rq_prev in xjl_m else None,
               roe_chg=_r(roe_now - roe_prev) if (roe_now is not None and roe_prev is not None) else None,
               base_neg=base_neg, narrowing=narrowing, turn_pos=turn_pos)
    return out

def prefilter_base(universe: Dict[str, Dict[str, Any]], local: Dict[str, Any], quote_date8: str) -> List[str]:
    out, skipped = [], {"st": 0, "pe": 0, "mcap": 0, "age": 0}
    for ts, q in universe.items():
        if not (q.get("kind") or "").startswith("GP-A"): continue
        pe, first = (q.get("pe_dyn") if q.get("pe_dyn") is not None else q.get("pe")), local["first_date"].get(ts)
        reason = ("st" if is_st(q["name"]) else "pe" if (pe is None or not (0 < pe <= 25)) else
                  "mcap" if (q.get("mcap") is None or q["mcap"] < 200) else "age" if (first and days_between(first, quote_date8) < 365) else None)
        if reason: skipped[reason] += 1
        else: out.append(ts)
    out.sort()
    log(f"分支三底稿：{len(out)} 只（剔除 ST {skipped['st']} / PE {skipped['pe']} / 市值 {skipped['mcap']} / 上市不足1年 {skipped['age']}）")
    return out

def dividend_filter(base: List[str], universe: Dict[str, Dict[str, Any]], cache: ed.EltCache,
                    quote_iso: str) -> Tuple[List[str], Dict[str, float], int, int]:
    out, div_map, missing, low = [], {}, 0, 0
    for ts in base:
        q = universe[ts]
        y = _ttm_yield(cache.get_dividend(q["code6"]), q.get("price"), quote_iso)
        if y is None: missing += 1
        elif y < 3.0: low += 1
        else:
            div_map[ts] = round(y, 4)
            out.append(ts)
    log(f"分支三股息率过滤：≥3% {len(out)} 只（missing {missing} / 低于3% {low}）")
    return out, div_map, missing, low

def build_branch3(candidates: List[str], universe: Dict[str, Dict[str, Any]], local: Dict[str, Any],
                  cache: ed.EltCache, conn: sqlite3.Connection, quote_date8: str, args,
                  div_map: Dict[str, float], quote_iso: str) -> Dict[str, Any]:
    rows = []
    for ts in candidates:
        q, code6 = universe[ts], universe[ts]["code6"]
        st = _pepb_stats(cache, code6, q.get("pe") if q.get("pe") is not None else q.get("pe_dyn"), q.get("pb"))
        _, _, low_pct = _low_pct(conn, q, quote_date8)
        temp = calc.temp_of(st["pe_pct"], float(args.emo), float(args.cap))
        zone, act = calc.zone_of(temp)
        rows.append({
            "code": code6, "ts_code": ts, "name": q["name"], "market": market_of(code6), "quote_time": q.get("quote_time"),
            "price": q.get("price"), "chg": q.get("chg"), "pe": q.get("pe_dyn") if q.get("pe_dyn") is not None else q.get("pe"),
            "pb": q.get("pb"), "min_pb": _r(st["min_pb"], 4), "min_pb_date": st["min_pb_date"], "min_pb_price": _r(st["min_pb_price"]),
            "pb_ratio": _r(st["pb_ratio"]), "min_pb_window": "10Y", "div": _r(div_map.get(ts)), "div_as_of": quote_date8,
            "div_stale": False, "pe_pct": _r(st["pe_pct"]), "pe_n": st["pe_n"], "pe_window": st["pe_as_of"],
            "value_as_of": st["pe_as_of"], "dist_low": _r(low_pct), "temp": temp, "zone": zone, "act": act,
            "baby": None if low_pct is None else ("贴合婴儿底" if low_pct <= 10 else ("已脱离底部" if low_pct <= 25 else "已反弹")), "mcap": q.get("mcap"),
        })
    return {
        "as_of": universe[candidates[0]]["quote_time"] if candidates else None, "quote_date": quote_date8, "div_as_of": quote_date8,
        "div_stale": False, "value_window": "5Y 分位（eltdx 10Y 序列子集）", "min_pb_window": "10Y",
        "value_as_of": max((r["value_as_of"] or "" for r in rows), default=None) or None, "value_errors": 0, "count": len(rows),
        "filters": {"mcap_min": 200, "pe_max": 25, "div_min": 3, "list_years_min": 1},
        "slider_default": {"emo": args.emo, "cap": args.cap}, "rows": rows,
    }

def build_branch4(pool: List[str], universe: Dict[str, Dict[str, Any]], local: Dict[str, Any],
                  cache: ed.EltCache, conn: sqlite3.Connection, quote_date8: str, quote_iso: str) -> Dict[str, Any]:
    rows = []
    for ts in pool:
        q, code6 = universe[ts], universe[ts]["code6"]
        st = _pepb_stats(cache, code6, q.get("pe") if q.get("pe") is not None else q.get("pe_dyn"), q.get("pb"))
        low, price, low_pct = _low_pct(conn, q, quote_date8)
        nh = _fin_rows(cache, code6, "zcfzb")[1]
        div = _dividend_value(cache.get_dividend(code6), price, _ttm_from(cache, code6, "lyb", "T051" if nh == 1 else "T030"), _shares(local, ts), quote_iso)
        fh, fh_raw = ((_fh_bank(bk := cache.get_bank(code6)), {"bank": bk}) if nh == 1 else (_fh_general(cache, code6) if nh == 0 else (None, {})))
        mine, mine_raw = _mine_risk(cache, code6, q["name"], nh)
        stab, roe_raw, profit_raw, margin_raw = _stability_raw(cache, code6, nh), _roe_raw(cache, code6, nh), _profit_raw(cache, code6, nh), _margin_raw(cache, code6, nh)
        dims: Dict[str, Optional[float]] = {
            **{k: None for k in calc.SCORE_WEIGHTS}, "valuation": calc.valuation_score(st["pe_pct"], st["pb_pct"]),
            "dividend": div["value"], "financial_health": fh, "mine_risk": mine, "lowpoint": calc.lowpoint_score(low_pct),
            "roe": calc.roe_score(roe_raw["ttm"], roe_raw["avg5"], roe_raw["std5"], bank=(nh == 1)),
            "profit": calc.profit_score(profit_raw["margin"], profit_raw["cash"], profit_raw["cv"], bank=(nh == 1)),
            "margin": calc.margin_score(margin_raw["kf_yoy"], margin_raw["rev_yoy"], margin_raw["ocf_yoy"], margin_raw["roe_chg"],
                                        broker=bool(margin_raw["broker"]), gmu_yoy=margin_raw["gmu_yoy"], base_neg=bool(margin_raw["base_neg"]),
                                        narrowing=bool(margin_raw["narrowing"]), turn_pos=bool(margin_raw["turn_pos"])),
            "stability": calc.stability_score(stab["cagr"], stab["cv"]),
        }
        avail_w = sum(calc.SCORE_WEIGHTS[k] for k, v in dims.items() if v is not None)
        partial, total = avail_w < 0.90, (calc.weighted_total(dims) if avail_w >= 0.30 else None)
        grade, action = (None, None) if partial else calc.grade_of(total)
        rows.append({
            "code": code6, "ts_code": ts, "name": q["name"], "score": total, "grade": grade, "action": action,
            "stars": None if partial else calc.stars_of(total), "partial": partial, "dims": dims, "pct_from_low": low_pct,
            "note": ("缺维，不出评级/五星/动作（分数仅作对账）" if partial and total is not None else ("有效权重不足 0.30，不出总分" if total is None else None)),
            "raw": {
                "pe": st["pe"], "pb": st["pb"], "div": div["yield"], "roe": roe_raw["ttm"], "roe_avg5": roe_raw["avg5"],
                "roe_std5": roe_raw["std5"], "net_margin": profit_raw["margin"], "cash": profit_raw["cash"], "q_cv": profit_raw["cv"],
                "margin_detail": margin_raw, "mcap": q.get("mcap"), "report_date": max((r[0] for r in _fin_rows(cache, code6, "lyb")[0]), default=None),
                "pe_pct": _r(st["pe_pct"]), "pb_pct": _r(st["pb_pct"]), "pe_n": st["pe_n"], "pb_n": st["pb_n"], "min_pb_window": "10Y",
                "year_low": _r(low), "price": _r(price), "dps_ttm": div["dps_ttm"], "years": div["years"], "payout": _r(div["payout"]),
                "cagr": stab["cagr"], "cv": stab["cv"], "fh": fh_raw, "mine": mine_raw,
            },
        })
    rows.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), r["code"]))
    periods: Dict[str, int] = {}
    for r in rows:
        if rd := r["raw"].get("report_date"): periods[rd] = periods.get(rd, 0) + 1
    return {
        "as_of": quote_date8, "version": "v2.0", "weights": calc.SCORE_WEIGHTS, "weights_sum": calc.SCORE_WEIGHTS_SUM,
        "dims": [{"key": k, "label": label, "weight": w} for k, label, w in calc.SCORE_DIMS],
        "missing_dims": [], "missing_reasons": {}, "missing_note": None,
        "weights_note": f"v2.0 九维权重合计 {calc.SCORE_WEIGHTS_SUM}（原样，不归一成 100%）；总分 = Σ(value×weight)/Σweight。",
        "mapping_note": "valuation：腾讯动态 PE/腾讯 PB 作当前值 + eltdx 5Y 分位；lowpoint：kline+factor 前复权 250 日最低；dividend：TTM 派息/现价 + 连续年数 + TTM派息/每股收益；financial_health：银行四项/一般三项；mine_risk：商誉/减值/ST 扣分制；roe/profit/margin：全部由 eltdx 三大报表（lyb/xjllb/zcfzb）直接计算，其中盈利边际变化按通用累计同比（35%扣非+30%营收+20%现金流+15%ROE变动）与券商单季差分同比（30%单季扣非+25%单季归母+25%单季营收+20%ROE同比）双口径实现；stability：原站 123 样本反解分段线性（max 残差 0.34）。",
        "version_note": "原站页面文案仍写 v1.1，服务端 /api/score 返回 score_version=v2.0；本卡已实现 v2.0 全部九维。",
        "bank_note": "原站 600036「核心一级资本 16.89%」实为一级资本充足率；本站按通达信银行专项真值 14.39% 计算（拨备覆盖 391.73%，研报口径 389.39% 仅并列备注）。",
        "pool_note": f"评分池 = 分支三候选 + 自选池/持仓 + 10 只基准样本，共 {len(rows)} 只；不是全市场。",
        "report_latest": max(periods, key=periods.get) if periods else None, "report_max": max(periods) if periods else None,
        "partial": False, "available_dims": [k for k, _, _ in calc.SCORE_DIMS], "available_weight": calc.SCORE_WEIGHTS_SUM,
        "count": len(rows), "rows": rows,
    }

def main(argv: Optional[Sequence[str]] = None) -> int:
    global DISABLE_HTTP_CACHE, DB_PATH, OUT_DIR, HTTP_CACHE_DIR
    ap = argparse.ArgumentParser(description="大霄观测产物生成")
    for flag, kw in (
        ("--data-dir", {"default": None}), ("--panel-dir", {"default": None}), ("--out", {"default": None}),
        ("--date", {"default": None}), ("--limit", {"type": int, "default": 0}), ("--fast", {"action": "store_true"}),
        ("--skip-eltdx", {"action": "store_true"}), ("--full", {"action": "store_true"}), ("--retry-failed", {"action": "store_true"}),
        ("--interval", {"type": float, "default": DEFAULT_INTERVAL}), ("--emo", {"type": float, "default": 75.0}),
        ("--cap", {"type": float, "default": 10.0}), ("--keep", {"type": int, "default": 20}),
        ("--no-cache", {"action": "store_true"}), ("--index-only", {"action": "store_true"}),
    ):
        ap.add_argument(flag, **kw)
    args = ap.parse_args(argv)
    DISABLE_HTTP_CACHE = bool(args.no_cache)
    if args.data_dir:
        dd = Path(args.data_dir).expanduser().resolve()
        DB_PATH = dd / "track_pool.db"
        if not args.out: OUT_DIR = dd / "panel_v2" / "daxiao"
    if args.out: OUT_DIR = Path(args.out).expanduser().resolve()
    HTTP_CACHE_DIR = OUT_DIR / "cache" / "http"
    for d in (OUT_DIR / "hist", OUT_DIR / "cache"): d.mkdir(parents=True, exist_ok=True)
    run_date8, t0, t0_mono = args.date or datetime.now().strftime("%Y%m%d"), time.perf_counter(), time.monotonic()

    log("1/7 沪深300日线（eltdx 主源 / 东财兜底）")
    bars = fetch_hs300()
    log(f"     {bars['dates'][0]} → {bars['dates'][-1]}，{len(bars['dates'])} 根（{bars.get('source') or 'eltdx'}）")
    log(f"2/7 指数 PE/点位（{len(INDEX_DEFS)} 只：中证 + 深市/蛋卷）")
    target_iso = _iso8(run_date8)
    target_trade = target_iso in bars["dates"]
    csi = fetch_all_indices(target_iso=target_iso, target_trade=target_trade,
                            attempts=(2 if args.index_only else 1) if target_trade else 1, no_cache=bool(args.no_cache))
    if "000300" not in csi:
        log("中证 000300 不可用：终止")
        return 2
    b1 = build_branch1(bars, csi["000300"])
    b2 = build_branch2(csi, csi["000300"]["pe"][-1][0] if csi["000300"].get("pe") else csi["000300"]["dates"][-1], target_iso)
    macro_doc = jzz_macro.fetch_macro(OUT_DIR / "cache", force=bool(args.no_cache))
    log(f"     宏观经济 {macro_doc.get('count', 0)} 项指标，最新期 {macro_doc.get('as_of')}")

    base_src = {"branch1_price": "东财 push2his 沪深300 日线（http）", "branch1_pe": "中证 index-perf（peg 字段，2012 起）",
                "macro": "国家统计局 (data.stats.gov.cn) 20 项核心指标"}
    mk_art = lambda fetch, sources, b3, b4: {
        "schema": 1, "plugin": "daxiao", "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "run_date": run_date8, "duration_s": round(time.perf_counter() - t0, 1), "fetch": fetch, "sources": sources,
        "branch1": b1, "branch2": b2, "branch3": b3, "branch4": b4, "macro": macro_doc,
    }
    latest_path = OUT_DIR / "daxiao_latest.json"
    if args.fast:
        old = _read_cache_json(latest_path) or {}
        prev_b3 = old["branch3"] if isinstance(old.get("branch3"), dict) and old["branch3"].get("rows") else {"as_of": target_iso, "count": 0, "rows": [], "note": "快速模式（已加载沪深300+14宽基指数+宏观20项；如需全市场蓝筹 F10 财报池请跑 --full）"}
        prev_b4 = old["branch4"] if isinstance(old.get("branch4"), dict) and old["branch4"].get("rows") else {"as_of": target_iso, "count": 0, "rows": []}
        write_outputs(mk_art({"ok": len(csi), "fail": 0, "stopped": False, "full": False, "fast": True},
                             {**base_src, "branch2_pe": "中证 index-perf + 蛋卷深市指数 PE"}, prev_b3, prev_b4), run_date8, args.keep)
        return 0
    if args.index_only:
        if not latest_path.is_file():
            log("--index-only：没有现成产物，先跑全量")
            return 3
        doc = json.loads(latest_path.read_text(encoding="utf-8"))
        doc.update(generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"), run_date=run_date8,
                   duration_s=round(time.perf_counter() - t0, 1), branch1=b1, branch2=b2, macro=macro_doc)
        write_outputs(doc, run_date8, args.keep)
        return 0

    log("3/7 腾讯全市场行情")
    conn = _ro_conn()
    try:
        latest_td = conn.execute("select max(trade_date) from kline").fetchone()[0]
        all_codes = [r[0] for r in conn.execute("select ts_code from kline where trade_date=?", (latest_td,))]
    finally:
        conn.close()
    universe = fetch_tencent(all_codes)
    log(f"     行情 {len(universe)}/{len(all_codes)} 只，交易日 {latest_td}")
    if not universe:
        log("腾讯行情全失败：终止")
        return 3
    quote_date8 = max((q.get("quote_date8") or "") for q in universe.values())
    quote_iso = _iso8(quote_date8)

    log("4/7 本地库")
    local = load_local_db()
    log(f"     本地库财报 {len(local['fund_latest'])} 只（股息率已改 eltdx TTM）")
    log("5/7 计算分支一/二/三候选")
    log(f"     分支一 {b1['as_of']} 温度 {b1['temp']}")
    log(f"     分支二 {b2['as_of']} 温度 {b2['rows'][0]['temp'] if b2['rows'] else None}")
    base = prefilter_base(universe, local, quote_date8)
    cache, client, conn2 = ed.EltCache(OUT_DIR / "cache" / "eltdx.sqlite"), ed.EltClient(interval=args.interval, timeout=3.0), _ro_conn()
    try:
        log("6/7 eltdx 取数（分支三股息率 → PE/PB 5Y、分红、三大报表、银行专项）")
        deadline = t0_mono + (3600.0 if args.full else ELT_BUDGET_S)
        if args.skip_eltdx or args.retry_failed:
            div_fetch = {"ok": 0, "fail": 0, "stopped": False, "total": len(base)}
        else:
            if not args.full and cache.count_pepb_codes() < 20:
                log("缓存未播种（pepb codes < 20）：先手工跑 --full，链上只做增量")
                return 4
            div_fetch = ensure_dividends(cache, client, base, run_date8, args, deadline)
            log(f"     分支三分红取数：成功 {div_fetch['ok']} / 失败 {div_fetch['fail']} / 预算用尽 {'是' if div_fetch['stopped'] else '否'}")
        candidates, div_map, _, _ = dividend_filter(base, universe, cache, quote_iso)
        todo = candidates[:args.limit] if args.limit else candidates
        pool = _pool_codes(universe, local, [{"ts_code": ts} for ts in todo])
        log(f"分支四评分池：{len(pool)} 只（F10 重的部分上限 {MAX_SCORE_POOL}）")
        if args.skip_eltdx:
            log("     跳过取数（--skip-eltdx）")
            fetch_info = {"ok": 0, "fail": 0, "stopped": False, "full": False}
        elif args.retry_failed:
            ri = retry_failed(cache, client, universe, run_date8)
            log(f"     补拉失败 {ri['total']} 条：成功 {ri['ok']} / 剩余 {ri['fail']}")
            fetch_info = {"ok": ri["ok"], "fail": ri["fail"], "stopped": False, "full": False}
        else:
            fetch_info = ensure_eltdx(cache, client, list(dict.fromkeys(list(todo) + list(pool))), pool, run_date8, args, deadline, force_full=bool(args.full))
            fetch_info["ok"] += div_fetch["ok"]
            fetch_info["fail"] += div_fetch["fail"]
            fetch_info["stopped"] = bool(fetch_info.get("stopped") or div_fetch.get("stopped"))
        log(f"     eltdx 请求成功 {fetch_info['ok']} / 失败 {fetch_info['fail']} / 预算用尽 {'是' if fetch_info.get('stopped') else '否'}")
        tot = fetch_info["ok"] + fetch_info["fail"]
        fetch_info["fail_rate"] = round(fetch_info["fail"] / tot, 4) if tot else 0.0
        if tot and fetch_info["fail_rate"] > 0.02:
            log(f"     失败率 {fetch_info['fail_rate'] * 100:.2f}% > 2%，需检查请求节奏/重试策略")
        b3 = build_branch3(todo, universe, local, cache, conn2, quote_date8, args, div_map, quote_iso)
        log(f"     分支三 {b3['count']} 行")
        b4 = build_branch4(pool, universe, local, cache, conn2, quote_date8, quote_iso)
        log(f"     分支四 {b4['count']} 只（有分 {sum(1 for r in b4['rows'] if r['score'] is not None)}）")
    finally:
        cache.close()
        conn2.close()

    write_outputs(mk_art(
        {"ok": fetch_info["ok"], "fail": fetch_info["fail"], "stopped": bool(fetch_info.get("stopped")), "full": bool(fetch_info.get("full")), "budget_s": ELT_BUDGET_S},
        {**base_src, "branch2_pe": "中证 index-perf（peg 字段，2012 起）", "branch3_quote": "腾讯 qt.gtimg.cn",
         "branch3_value": "eltdx stock_pepb_percentile（5Y）", "branch3_div": "eltdx dividend_financing（TTM 派息 / 现价，div_as_of=行情日）",
         "branch4_value": "eltdx stock_pepb_percentile / finance_report / dividend_financing / 7709 文本 F10", "local_db": "data/track_pool.db（股本 / kline+factor / 财报）"},
        b3, b4), run_date8, args.keep)
    if fetch_info.get("stopped"):
        log("eltdx 预算用尽：产物已写，但部分票未拉到当日数据（页面按每只票数据日期标注）")
        return 4
    if tot and fetch_info["fail"] > max(5, tot * 0.05):
        log(f"eltdx 失败率过高（{fetch_info['fail']}/{tot}）：产物已写，链上告警")
        return 4
    return 0

if __name__ == "__main__":
    sys.exit(main())
