# -*- coding: utf-8 -*-
"""大霄观测 · 产物生成脚本（收盘链 `daxiao_obs` 步骤），落 `daxiao_<date>.json` + `daxiao_latest.json`。"""
from __future__ import annotations

import argparse, gzip, json, math, os, sqlite3, ssl, statistics, sys, time, urllib.parse, urllib.request
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

PROJECT = Path(__file__).resolve().parents[2]
for _p in (str(PROJECT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from app.plugins.daxiao import calc  # noqa: E402
from tools._common import default_ws, fmt_d10, now_str, read_json, resolve_path, ro_connect, safe_float, today_d8, write_json_atomic  # noqa: E402
import eltdx_data as ed  # noqa: E402
import jzz_macro  # noqa: E402

WS = default_ws()
DB_PATH, OUT_DIR = WS / "data/track_pool.db", resolve_path(os.environ.get("PANEL_V2_OUT_DIR"), WS / "data/panel_v2") / "daxiao"
HTTP_CACHE_DIR = OUT_DIR / "cache/http"
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
UA_EM = {"User-Agent": _UA, "Referer": "https://quote.eastmoney.com/", "Accept": "*/*"}
UA_CS, _UA_QQ = {"User-Agent": _UA, "Referer": "https://www.csindex.com.cn/"}, {"User-Agent": _UA, "Referer": "https://gu.qq.com/"}
UA_DJ = {"User-Agent": _UA, "Referer": "https://danjuanfunds.com/", "Accept": "application/json, text/plain, */*"}
_SSL_CTX = ssl._create_unverified_context()
_DIRECT_OP = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=_SSL_CTX))
_SYS_OP = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_SSL_CTX))
INDEX_DEFS: Tuple[Tuple[str, str, str, str, Optional[str]], ...] = (
    ("000001", "上证综指", "宽基", "csi", None), ("399001", "深证成指", "宽基", "sz_dj", "SZ399001"),
    ("399006", "创业板指", "双创", "sz_dj", "SZ399006"), ("000688", "科创50", "双创", "csi", None),
    ("931643", "科创创业50", "双创", "csi", None), ("000016", "上证50", "宽基", "csi", None),
    ("000300", "沪深300", "宽基", "csi", None), ("399330", "深证100", "宽基", "sz_dj", "SZ399330"),
    ("000905", "中证500", "宽基", "csi", None), ("000852", "中证1000", "宽基", "csi", None),
    ("932000", "中证2000", "宽基", "csi", None), ("000985", "中证全指", "宽基", "csi", None),
    ("899050", "北证50", "双创", "csi", None), ("000922", "中证红利", "风格", "csi", None),
)
GDP_RATIO = {"上证综指": 55.0, "深证成指": 34.0, "上证50": 48.0, "沪深300": 50.0, "中证500": 25.0, "中证1000": 18.0, "中证全指": 75.0}
BENCHMARK_CODES = ("300750", "600000", "600036", "600519", "601318", "601857", "601899", "000001", "000002", "002415")
DEFAULT_INTERVAL, MAX_SCORE_POOL, ELT_BUDGET_S, DISABLE_HTTP_CACHE = 0.5, 80, 960, False
_DOMESTIC_DIRECT_HOSTS = ("csindex.com.cn", "danjuanfunds.com", "eastmoney.com", "gtimg.cn", "stats.gov.cn")

_r = lambda v, n=2: None if v is None else round(v, n)
_prev_yr = lambda rq: f"{int(rq[:4]) - 1}-{rq[5:]}"
_ts_iso = lambda ts: datetime.utcfromtimestamp(float(ts) / 1000.0 + 8 * 3600).strftime("%Y-%m-%d")
_fresh_json = lambda p, age: read_json(p) if (p.is_file() and time.time() - p.stat().st_mtime < age) else None
_band = lambda v, full, zero, rev=False: None if v is None else max(0.0, min(100.0, ((zero - v) / (zero - full) if rev else (v - zero) / (full - zero)) * 100.0))
_pct_chg = lambda a, b: (a / b - 1.0) * 100.0 if (a is not None and b is not None and b > 0) else None
_pick_series = lambda rows, p, fb, rq: ed._series(rows, fb) if (s := ed._series(rows, p)).get(rq) is None else s
_em_kline_url = lambda secid, lmt: "http://push2his.eastmoney.com/api/qt/stock/kline/get?" + urllib.parse.urlencode(
    {"secid": secid, "ut": "fa5fd1943c7b386f172d6893dbfba10b", "fields1": "f1,f2,f3,f4,f5,f6", "fields2": "f51,f52,f53,f54,f55,f56,f57,f58", "klt": "101", "fqt": "1", "end": "20500101", "lmt": str(lmt)})

def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)
def is_st(name: str) -> bool:
    return ("ST" in (name or "").upper()) or ("退" in (name or ""))
def _prefer_direct(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in _DOMESTIC_DIRECT_HOSTS)
def days_between(d8: str, d8b: str) -> int:
    try:
        return (datetime.strptime(d8b[:8], "%Y%m%d") - datetime.strptime(d8[:8], "%Y%m%d")).days
    except (TypeError, ValueError):
        return 0
def _weighted_bands(parts: Sequence[Tuple[Optional[float], float]]) -> Optional[float]:
    valid = [(s, w) for s, w in parts if s is not None]
    return round(sum(s * w for s, w in valid) / sum(w for _, w in valid), 2) if valid else None
def _roe_ttm_at(c010_s: Dict[str, Optional[float]], eq_s: Dict[str, Optional[float]], rq: str) -> Optional[float]:
    v, e1, e0 = ed._ttm(c010_s, rq), eq_s.get(rq), eq_s.get(_prev_yr(rq))
    return (v / ((e1 + e0) / 2.0) * 100.0) if (v is not None and e1 and e0 and (e1 + e0) != 0) else None
def _sq_val(cum: Dict[str, Optional[float]], rq: str) -> Optional[float]:
    if (v := cum.get(rq)) is None or rq[5:] == "03-31":
        return v
    prev_md = {"06-30": "03-31", "09-30": "06-30", "12-31": "09-30"}.get(rq[5:])
    return None if (vp := cum.get(f"{rq[:4]}-{prev_md}") if prev_md else None) is None else (v - vp)
def _cache_fresh(cache: ed.EltCache, code6: str, interface: str, days: int = 7) -> bool:
    try:
        return bool(last := cache.last_ok(code6, interface)) and (datetime.now() - datetime.strptime(last[:10], "%Y-%m-%d")).days < days
    except ValueError:
        return False
def market_of(code6: str) -> str:
    return next((lbl for pfxs, lbl in ((("600", "601", "603", "605"), "沪市主板"), (("688", "689"), "科创板"),
                 (("300", "301", "302"), "创业板"), (("000", "001", "002", "003"), "深市主板"), (("4", "8", "92"), "北交所")) if code6.startswith(pfxs)), "其他")

def http_get(url: str, headers: Dict[str, str], timeout: float = 30.0, retries: int = 3) -> bytes:
    last, direct = None, _prefer_direct(url)
    for attempt in range(retries + 1):
        op = _DIRECT_OP if (direct and (attempt < retries or retries == 0)) else _SYS_OP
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
    return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
def write_outputs(artifact: Dict[str, Any], run_date8: str, keep: int) -> Path:
    latest = OUT_DIR / "daxiao_latest.json"
    for p in (OUT_DIR / f"hist/daxiao_{run_date8}.json", latest, OUT_DIR / "latest.json"):
        write_json_atomic(p, artifact, compact=True)
    for old in sorted((OUT_DIR / "hist").glob("daxiao_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[keep:]:
        try:
            old.unlink()
        except OSError:
            pass
    log(f"7/7 已写入 {latest}（{latest.stat().st_size / 1024:.1f} KB，耗时 {artifact['duration_s']:.1f}s）")
    return latest
def cached_json(key: str, url: str, headers: Dict[str, str], max_age_s: float = 6 * 3600, force: bool = False, timeout: float = 30.0, retries: int = 2) -> Any:
    path = HTTP_CACHE_DIR / f"{key}.json"
    if not (DISABLE_HTTP_CACHE or force) and (cached := _fresh_json(path, max_age_s)) is not None:
        return cached
    write_json_atomic(path, doc := http_json(url, headers, timeout=timeout, retries=retries), compact=True)
    return doc
def _load_latest_http_cache(prefix: str) -> Tuple[Optional[Any], Optional[str]]:
    for p in (sorted(HTTP_CACHE_DIR.glob(prefix + "*.json"), key=lambda p: (p.name, p.stat().st_mtime), reverse=True) if HTTP_CACHE_DIR.is_dir() else ()):
        if p.stat().st_size > 2 and (doc := read_json(p)):
            tag = p.stem[len(prefix):] if p.stem.startswith(prefix) else ""
            return doc, (tag[:8] if len(tag) >= 8 and tag[:8].isdigit() else None)
    return None, None
def _cached_or_stale(key: str, url: str, headers: Dict[str, str], max_age_s: float, force: bool, timeout: float, retries: int, prefix: str, err_label: str) -> Tuple[Any, bool]:
    try:
        return cached_json(key, url, headers, max_age_s=max_age_s, force=force, timeout=timeout, retries=retries), False
    except Exception as exc:  # noqa: BLE001
        if doc := _load_latest_http_cache(prefix)[0]:
            return doc, True
        raise RuntimeError(f"{err_label}：{exc}") from exc
def _parse_em_klines(doc: Any) -> Tuple[List[str], List[float], List[float], str]:
    data = (doc or {}).get("data") or {}
    rows = [p for line in (data.get("klines") or []) if len(p := line.split(",")) >= 7]
    return [p[0] for p in rows], [float(p[2]) for p in rows], [float(p[6]) for p in rows], (data.get("name") or "沪深300")
def _fetch_eltdx_index_kline(symbol: str, min_bars: int = 200) -> Optional[Dict[str, Any]]:
    try:
        import eltdx  # noqa: PLC0415
        ser = eltdx.Client().bars.get(symbol, period="day", all_pages=True, page_size=800)
        bars = [b for b in (getattr(ser, "bars", None) or getattr(ser, "items", None) or []) if getattr(b, "time", None) is not None and getattr(b, "close", None) is not None]
        if len(bars) >= min_bars:
            return {"dates": [b.time.strftime("%Y-%m-%d") if hasattr(b.time, "strftime") else str(b.time)[:10] for b in bars],
                    "closes": [float(b.close) for b in bars], "amounts": [float(getattr(b, "amount", 0.0) or 0.0) for b in bars], "source": "eltdx"}
    except Exception as exc:  # noqa: BLE001
        log(f"  eltdx 指数日线 {symbol} 失败（转备用源）：{exc}")
    return None
def _fetch_tencent_index_kline(symbol: str, count: int = 800) -> Optional[Dict[str, Any]]:
    try:
        item = ((http_json(f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{count},qfq", _UA_QQ, timeout=15.0, retries=1) or {}).get("data") or {}).get(symbol) or {}
        if rows := [r for r in (item.get("qfqday") or item.get("day") or []) if isinstance(r, list) and len(r) >= 3]:
            return {"dates": [str(r[0])[:10] for r in rows], "closes": [float(r[2]) for r in rows], "source": "tencent"}
    except Exception as exc:  # noqa: BLE001
        log(f"  腾讯指数日线 {symbol} 失败：{exc}")
    return None
def fetch_hs300() -> Dict[str, Any]:
    end, eltdx_cache = today_d8(), HTTP_CACHE_DIR / f"hs300_eltdx_{today_d8()}.json"
    if not DISABLE_HTTP_CACHE and (cached := _fresh_json(eltdx_cache, 600)) and len(cached.get("dates") or []) >= 800:
        return cached
    if res := _fetch_eltdx_index_kline("sh000300", min_bars=800):
        return write_json_atomic(eltdx_cache, out := {"name": "沪深300", **res}, compact=True) and out or out
    try:
        dates, closes, amounts, name = _parse_em_klines(cached_json(f"hs300_{end}", _em_kline_url("1.000300", 8000), UA_EM, max_age_s=600))
        if len(dates) >= 800:
            return {"name": name, "dates": dates, "closes": closes, "amounts": amounts, "source": "eastmoney"}
    except Exception as exc:  # noqa: BLE001
        log(f"  东财沪深300日线失败（尝试缓存兜底）：{exc}")
    for prefix in ("hs300_eltdx_", "hs300_"):
        doc, tag = _load_latest_http_cache(prefix)
        out = (doc if prefix == "hs300_eltdx_" else dict(zip(("dates", "closes", "amounts", "name"), _parse_em_klines(doc)), source="cache")) if doc else {}
        if len(out.get("dates") or []) >= 800:
            log(f"  沪深300日线回退至 {tag or '历史'} {'eltdx' if prefix == 'hs300_eltdx_' else '东财'}缓存")
            return out
    raise RuntimeError("沪深300日线不可用（eltdx、东财及本地缓存均失败）")
def _parse_csi_doc(code: str, doc: Any) -> Dict[str, Any]:
    dates, closes, pe_pairs = [], [], []
    for r in (doc or {}).get("data") or []:
        if d := (fmt_d10(r.get("tradeDate")) or str(r.get("tradeDate") or "")):
            dates.append(d)
            closes.append(None if r.get("close") is None else float(r["close"]))
            if (peg := safe_float(r.get("peg"))) is not None:
                pe_pairs.append((d, peg))
    if not dates:
        raise RuntimeError(f"中证 {code} 返回空序列")
    return {"code": code, "dates": dates, "closes": closes, "pe": pe_pairs}
def fetch_csi(code: str, start: str = "20120101", force: bool = False, timeout: float = 30.0, retries: int = 2) -> Dict[str, Any]:
    end = today_d8()
    return _parse_csi_doc(code, cached_json(f"csi_{code}_{end}", f"https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode={code}&startDate={start}&endDate={end}", UA_CS, max_age_s=600, force=force, timeout=timeout, retries=retries))
def fetch_sz_index(code: str, dj_code: str, force: bool = False, timeout: float = 30.0, retries: int = 2) -> Dict[str, Any]:
    end, stale = today_d8(), False
    if ek := _fetch_eltdx_index_kline("sz" + code, min_bars=120):
        dates, closes = ek["dates"][-2500:], [float(x) for x in ek["closes"][-2500:]]
    elif tk := _fetch_tencent_index_kline("sz" + code, count=800):
        dates, closes = tk["dates"], [float(x) for x in tk["closes"]]
    else:
        kdoc, stale = _cached_or_stale(f"idx_kline_{code}_{end}", _em_kline_url("0." + code, 2500), UA_EM, 600, force, timeout, retries, f"idx_kline_{code}_", f"深市指数 {code} 日线空")
        dates, closes, _, _ = _parse_em_klines(kdoc)
    if not dates:
        raise RuntimeError(f"深市指数 {code} 日线空")
    pdoc, pe_stale = _cached_or_stale(f"dj_pe_{dj_code}_{end}", f"https://danjuanfunds.com/djapi/index_eva/pe_history/{dj_code}?day=all", UA_DJ, 3600, force, timeout, retries, f"dj_pe_{dj_code}_", f"蛋卷 PE {dj_code} 失败且无本地缓存")
    pe_map = {_ts_iso(r["ts"]): float(r["pe"]) for r in ((pdoc or {}).get("data") or {}).get("index_eva_pe_growths") or [] if r.get("ts") is not None and r.get("pe") is not None}
    try:
        for it in ((cached_json(f"dj_eva_list_{end}", "https://danjuanfunds.com/djapi/index_eva/dj", UA_DJ, max_age_s=1800, force=force, timeout=timeout, retries=1) or {}).get("data") or {}).get("items") or []:
            if it.get("index_code") == dj_code and it.get("pe"):
                dt = _ts_iso(it["ts"]) if it.get("ts") else dates[-1]
                pe_map[dates[-1] if dt >= dates[-1] else dt] = float(it["pe"])
                break
    except Exception:  # noqa: BLE001
        pass
    return {"code": code, "dates": dates, "closes": closes, "pe": sorted((d, v) for d, v in pe_map.items() if v > 0), **({"stale_cache": True} if (stale or pe_stale) else {})}
def fetch_all_indices(target_iso: str, target_trade: bool, attempts: int = 1, no_cache: bool = False, retry_wait_s: float = 60.0, rescue_wait_s: float = 2.5) -> Dict[str, Dict[str, Any]]:
    csi: Dict[str, Dict[str, Any]] = {}
    def _try(item, force: bool, timeout: float = 30.0, retries: int = 2, rescue: bool = False) -> bool:
        code, name, cat, src, dj = item
        try:
            res = fetch_sz_index(code, dj, force=force, timeout=timeout, retries=retries) if (src == "sz_dj" and dj) else fetch_csi(code, force=force, timeout=timeout, retries=retries)
            csi[code], last = res, (res["pe"][-1][0] if res["pe"] else "—")
            detail = "" if rescue else f"{len(res['dates'])} 行 / PE {len(res['pe'])} 个 / "
            log(f"     {'[补捞成功] ' if rescue else ''}{code} {name}({cat})  {detail}末 {last}{' [缓存]' if res.get('stale_cache') else ''}")
            return True
        except RuntimeError as exc:
            if not rescue:
                log(f"     {code} {name} 失败（纳入补捞队列）：{exc}")
                return False
            fb = None
            if src != "sz_dj" and (doc := _load_latest_http_cache(f"csi_{code}_")[0]):
                try:
                    fb = {**_parse_csi_doc(code, doc), "stale_cache": True}
                except RuntimeError:
                    pass
            if fb and code not in csi:
                csi[code] = fb
                log(f"     [缓存兜底] {code} {name}({cat})  暂沿用 {fb['pe'][-1][0] if fb.get('pe') else '—'} 缓存")
            else:
                log(f"     [补捞失败] {code} {name}：{exc}")
            return False
    for attempt in range(1, max(1, attempts) + 1):
        if attempt > 1:
            log(f"     中证当日未发布，{retry_wait_s:.0f}s 后重试（{attempt}/{attempts}）")
            time.sleep(retry_wait_s)
        failed = []
        for item in INDEX_DEFS:
            if attempt > 1 and (ex := csi.get(item[0])) and not ex.get("stale_cache") and ex.get("pe") and ex["pe"][-1][0] == target_iso:
                continue
            if not _try(item, force=(attempt > 1 or no_cache)):
                failed.append(item)
            time.sleep(0.25)
        if failed:
            log(f"     补捞本轮失败的 {len(failed)} 只指数（冷却 {rescue_wait_s:.1f}s）")
            time.sleep(rescue_wait_s)
            for item in failed:
                _try(item, force=True, timeout=35.0, retries=3, rescue=True)
                time.sleep(0.6)
        if (csi.get("000300", {}).get("pe") or [[None]])[-1][0] == target_iso or not target_trade:
            break
    return csi
def fetch_tencent(ts_codes: Sequence[str], batch: int = 60) -> Dict[str, Dict[str, Any]]:
    mkt = {"SH": "sh", "SZ": "sz", "BJ": "bj"}
    pairs = [(c, mkt[ex.upper()] + code) for c in ts_codes for code, _, ex in (c.partition("."),) if ex.upper() in mkt]
    out, total = {}, math.ceil(len(pairs) / batch)
    for i in range(0, len(pairs), batch):
        chunk = pairs[i:i + batch]
        try:
            raw = http_get("https://qt.gtimg.cn/q=" + ",".join(qq for _, qq in chunk), _UA_QQ, timeout=20)
        except RuntimeError as exc:
            log(f"  腾讯行情批次 {i // batch + 1}/{total} 失败：{exc}")
            time.sleep(0.4)
            continue
        by_qq = {qq: ts for ts, qq in chunk}
        for line in raw.decode("gbk", "replace").strip().split(";"):
            head, sep, val = line.strip().partition('="')
            if sep and (ts_code := by_qq.get(head.replace("v_", "").strip())) and len(p := val.rstrip('"').split("~")) >= 62:
                qt = (p[30] or "").strip()
                out[ts_code] = {"ts_code": ts_code, "name": p[1], "code6": p[2], "price": safe_float(p[3]), "prev_close": safe_float(p[4]),
                                "quote_time": f"{qt[:4]}-{qt[4:6]}-{qt[6:8]} {qt[8:10]}:{qt[10:12]}" if len(qt) >= 14 else None, "quote_date8": qt[:8],
                                "chg": safe_float(p[32]), "low": safe_float(p[34]), "pe": safe_float(p[39]), "pe_dyn": safe_float(p[52]),
                                "pe_static": safe_float(p[53]), "float_mcap": safe_float(p[44]), "mcap": safe_float(p[45]), "pb": safe_float(p[46]), "kind": p[61]}
        time.sleep(0.15)
    return out
def build_branch1(bars: Dict[str, Any], csi_300: Dict[str, Any]) -> Dict[str, Any]:
    b1 = calc.build_branch1(bars["dates"], bars["closes"], bars["amounts"], csi_300["pe"])
    pe_last, (zone, act) = (csi_300["pe"][-1][0] if csi_300.get("pe") else None), calc.zone_of(b1["temp"])
    return {**b1, "index_name": bars["name"], "updated": now_str(), "zone": zone, "act": act, "pe_as_of": pe_last,
            "pe_stale": bool(pe_last and b1.get("as_of") and pe_last != b1["as_of"]),
            "pe_gap_days": days_between((pe_last or "").replace("-", ""), (b1.get("as_of") or "").replace("-", "")),
            "method": "价格位置 30% + 均线偏离 20% + 中期动量 15% + 估值位置 25% + 成交热度 10%；每项 0–100 加权求和",
            "valuation_window": "中证 index-perf 的 PE（peg 字段）自 2012-01-01 起",
            "notes": ["PE 分位窗口：中证口径 2012 起，原站为乐咕 2005 起，窗口不同分位不可直接对比。", "价格/均线/动量/成交额来自东财沪深300 日线（前复权）。"]}
def build_branch2(csi: Dict[str, Dict[str, Any]], as_of: str, target: Optional[str] = None) -> Dict[str, Any]:
    rows = []
    for code, name, cat, src, _ in INDEX_DEFS:
        base_row = {"code": code, "name": name, "type": cat, "gdp": GDP_RATIO.get(name)}
        if not (series := csi.get(code)) or not series.get("pe"):
            rows.append({**dict.fromkeys(("close", "chg_20d", "price_pct", "pe", "pe_pct", "temp", "zone", "act", "one", "pe_window", "pe_window_type")),
                         **base_row, "price_n": 0, "pe_n": 0, "sig": {"cap": "持平", "hj": "不动", "sb": "不动", "emo": "中性"}, "note": "指数估值序列不可用"})
            continue
        cv, pe_vals = [float(c) for c in (series.get("closes") or []) if c is not None], [p for _, p in series["pe"]]
        win_c, pe_now, start_d, pe_as_of = cv[-750:], pe_vals[-1], series["pe"][0][0], series["pe"][-1][0]
        lo_c, hi_c = (min(win_c), max(win_c)) if len(win_c) >= 20 else (0.0, 0.0)
        cap, hj, sb, emo = calc.entry_signals_from_pct(pct := calc.pct_rank(pe_vals, pe_now))
        zone, act = calc.zone_of(temp := calc.temp_of(pct, calc.EMO_MAP[emo], (calc.CAP_MAP[cap] + calc.CAP_MAP[hj] + calc.CAP_MAP[sb]) / 3.0))
        rows.append({**base_row, "close": round(cv[-1], 2) if cv else None,
                     "chg_20d": round((cv[-1] / cv[-21] - 1.0) * 100.0, 2) if len(cv) > 21 and cv[-21] else None,
                     "price_pct": round((win_c[-1] - lo_c) / (hi_c - lo_c) * 100.0, 2) if hi_c > lo_c else None,
                     "price_n": len(win_c), "pe": round(pe_now, 2), "pe_pct": _r(pct), "sig": {"cap": cap, "hj": hj, "sb": sb, "emo": emo},
                     "temp": temp, "zone": zone, "act": act, "one": calc.one_liner(temp), "pe_window": start_d,
                     "pe_window_type": "近1月" if len(pe_vals) < 60 else (f"{start_d[:4]}起" if start_d[:4].isdigit() else "全历史"),
                     "pe_n": len(pe_vals), "pe_as_of": pe_as_of, "pe_source": "蛋卷估值" if src == "sz_dj" else "中证指数",
                     **({"stale_cache": True, "note": f"当日抓取超时，暂沿用 {pe_as_of or '历史'} 缓存"} if series.get("stale_cache") else {})})
    pe300 = csi.get("000300", {}).get("pe") or []
    return {"as_of": as_of, "pe_as_of": pe300[-1][0] if pe300 else None,
            "source_note": (f"中证当日未发布（最新 {as_of}），不是本地抓取失败" if target and as_of != target else None), "rows": rows,
            "window_note": "覆盖宽基/双创/风格 14 只核心指数；点位位置为近 3 年（750 交易日）收盘价区间分位；PE 分位基于各自全量可用历史（中证 2012 起或指数发布以来，深市指数由蛋卷 10Y 估值历史+当期快照补齐）。",
            "signal_note": "定性信号由该指数自身 PE 分位自动派生（≤45 增持/入场/偏冷，≤65 持平/不动/中性，>65 减持/偏热）；默认只读自动展示，可切至沙盘试算模式手改。"}
def _dispatch_eltdx(cache: ed.EltCache, client: ed.EltClient, ts: str, code6: str, iface: str, run_date: str, now: str, full: bool = False) -> Tuple[bool, Optional[int]]:
    nh_out: Optional[int] = None
    try:
        if iface in ("pepb_0", "pepb_1"):
            ind = iface[-1]
            if not (rows := ([v for _, v in sorted({r[0]: r for pg in (1, 2) for r in client.pepb(ts, ind, page=pg)}.items())] if full else client.pepb(ts, ind))):
                raise RuntimeError("empty")
            cache.put_pepb(code6, ind, rows, now, replace=full)
        elif iface == "dividend":
            cache.put_dividend(code6, client.dividend(ts), now)
        elif iface.startswith("fin_"):
            rows, nh_out = client.finance(ts, iface[4:])
            cache.put_finance(code6, iface[4:], rows, nh_out, now)
        elif iface == "bank":
            if not (m := client.bank_metrics(ts)):
                raise RuntimeError("empty")
            cache.put_bank(code6, m.get("rq") or run_date, m, now)
        cache.log(code6, iface, run_date, True)
        return True, nh_out
    except Exception as exc:  # noqa: BLE001
        cache.log(code6, iface, run_date, False, f"{type(exc).__name__}: {exc}")
        return False, nh_out
def _sync_eltdx(cache: ed.EltCache, client: ed.EltClient, args, base: List[str], universe: Dict[str, Dict[str, Any]], run_date: str, quote_iso: str, deadline: float) -> Tuple[List[str], List[str], Dict[str, float], Dict[str, Any]]:
    now, ok, fail, stopped = now_str(), 0, 0, False
    def _run(ts: str, c6: str, iface: str, full: bool = False) -> Optional[int]:
        nonlocal ok, fail
        res, nh_new = _dispatch_eltdx(cache, client, ts, c6, iface, run_date, now, full=full)
        ok, fail = ok + res, fail + (not res)
        return nh_new
    def _iter_budget(items: List[str], label: str, step: int):
        nonlocal stopped
        for idx, ts in enumerate(items, 1):
            if stopped or time.monotonic() >= deadline:
                stopped = True
                return
            if idx == 1 or idx % step == 0:
                log(f"  {label} {idx}/{len(items)} {ts.split('.')[0]}")
            yield ts, ts.split(".")[0]
    _sync_if = lambda ts, c6, key, has, daily=False, full=False: None if (not args.full and (cache.fetched_today(c6, key, run_date) if daily else _cache_fresh(cache, c6, key)) and has) else _run(ts, c6, key, full=full)
    if not (args.skip_eltdx or args.retry_failed):
        for ts, c6 in _iter_budget(base, "分支三分红", 50):
            _sync_if(ts, c6, "dividend", cache.get_dividend(c6))
    candidates, div_map, missing, low = [], {}, 0, 0
    for ts in base:
        price = universe[ts].get("price")
        dps, has = _ttm_dps(cache.get_dividend(universe[ts]["code6"]), quote_iso) if (price and price > 0) else (0.0, False)
        if not has:
            missing += 1
        elif (y := dps / price * 100.0) < 3.0:
            low += 1
        else:
            div_map[ts], _ = round(y, 4), candidates.append(ts)
    log(f"分支三股息率过滤：≥3% {len(candidates)} 只（missing {missing} / 低于3% {low}）")
    todo, by_c6 = (candidates[:args.limit] if args.limit else candidates), {q["code6"]: ts for ts, q in universe.items() if q.get("code6")}
    pri_list = [by_c6[c6] for c6 in BENCHMARK_CODES if by_c6.get(c6) in universe]
    with ro_connect(DB_PATH) as conn:
        pri_list.extend(ts for sql in ("select ts_code from pool where status='active'", "select ts_code from holdings") for (ts,) in conn.execute(sql) if ts in universe)
    pool, pri = list(dict.fromkeys([ts for ts in todo if ts in universe] + pri_list)), set(pri_list)
    if len(pool) > MAX_SCORE_POOL:
        pool = [ts for ts in pool if ts in pri] + sorted([ts for ts in pool if ts not in pri], key=lambda ts: -(universe[ts].get("mcap") or 0))[:max(0, MAX_SCORE_POOL - len(pri))]
    if args.retry_failed:
        for c6, iface in cache.failed_today(run_date):
            if (ts := by_c6.get(c6)) and (iface in ("pepb_0", "pepb_1", "dividend", "bank") or iface.startswith("fin_")):
                _run(ts, c6, iface, full=True)
    elif not args.skip_eltdx:
        for ts, c6 in _iter_budget(list(dict.fromkeys(todo + pool)), "PE/PB", 20):
            for ind, key in (("0", "pepb_0"), ("1", "pepb_1")):
                _sync_if(ts, c6, key, cache.get_pepb(c6, ind), daily=True, full=bool(args.full))
        for ts, c6 in _iter_budget(pool, "财报/分红", 10):
            _sync_if(ts, c6, "dividend", cache.get_dividend(c6))
            nh = 0
            for rt in ("zcfzb", "lyb", "xjllb"):
                cached = cache.get_finance(c6, rt)
                nh = cached[0][2] if (not args.full and _cache_fresh(cache, c6, "fin_" + rt) and cached) else (nh_new if (nh_new := _run(ts, c6, "fin_" + rt)) is not None else nh)
            if nh == 1:
                _sync_if(ts, c6, "bank", cache.get_bank(c6))
    info = {"ok": ok, "fail": fail, "stopped": stopped, "full": bool(args.full and not (args.skip_eltdx or args.retry_failed)), "fail_rate": round(fail / (ok + fail), 4) if (ok + fail) else 0.0, "budget_s": ELT_BUDGET_S}
    log(f"     评分池 {len(pool)} 只 / eltdx 成功 {ok} / 失败 {fail} / 预算用尽 {'是' if stopped else '否'}")
    return todo, pool, div_map, info
def _pepb_stats(cache: ed.EltCache, code6: str, pe_now: Optional[float] = None, pb_now: Optional[float] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {**dict.fromkeys(("pe", "pb", "pe_pct", "pb_pct", "pe_as_of", "pb_as_of", "min_pb", "min_pb_date", "min_pb_price", "pb_ratio")), "pe_n": 0, "pb_n": 0, "min_pb_window": "10Y"}
    for ind, pfx, now_v in (("0", "pe", pe_now), ("1", "pb", pb_now)):
        if rows := cache.get_pepb(code6, ind):
            cut = (datetime.strptime(last := rows[-1][0], "%Y-%m-%d") - timedelta(days=365 * 5)).strftime("%Y-%m-%d")
            win, cur = [v for d, v, _ in rows if d >= cut], (now_v if (now_v is not None and now_v > 0) else rows[-1][1])
            out.update({pfx: cur, f"{pfx}_as_of": last, f"{pfx}_n": len(win), f"{pfx}_pct": (sum(1 for v in win if v <= cur) / len(win) * 100 if len(win) >= 250 else None)})
            if ind == "1":
                lo = min(rows, key=lambda x: x[1])
                out.update(min_pb=lo[1], min_pb_date=lo[0], min_pb_price=lo[2], pb_ratio=(cur / lo[1] if lo[1] else None))
    return out
def _low_pct(conn: sqlite3.Connection, q: Dict[str, Any], quote_date8: str) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    rows = conn.execute("select k.low, f.qfq_scale, f.qfq_offset from kline k left join factor f on f.ts_code=k.ts_code and f.trade_date=k.trade_date where k.ts_code=? order by k.trade_date desc limit 250", (q["ts_code"],)).fetchall()
    vals = [low * scale + (off or 0.0) if scale is not None else low for low, scale, off in rows if low is not None]
    low, price, today_low = (min(vals) if vals else None), q.get("price"), q.get("low")
    if q.get("quote_date8") != quote_date8 or not price or price <= 0 or today_low is None or today_low <= 0 or low is None:
        return low, price, None
    return (low := min(low, today_low)), price, (price / low - 1.0) * 100.0
def _ttm_dps(div_rows: List[Dict[str, Any]], quote_date: str) -> Tuple[float, bool]:
    cut = (datetime.strptime(quote_date, "%Y-%m-%d") - timedelta(days=365)).strftime("%Y-%m-%d")
    dps_list = [dps for r in div_rows if (dps := ed.parse_dps(r.get("plan") or "")) and r.get("ex_date") and cut <= r["ex_date"] <= quote_date]
    return sum(dps_list), bool(dps_list)
def _dividend_value(div_rows: List[Dict[str, Any]], price: Optional[float], parent_ttm: Optional[float], shares: Optional[float], quote_date: str) -> Dict[str, Any]:
    out: Dict[str, Any] = dict.fromkeys(("yield", "years", "payout", "dps_ttm", "value"))
    dps_ttm, has_ttm = _ttm_dps(div_rows, quote_date) if price else (0.0, False)
    if not has_ttm:
        return out
    out["dps_ttm"], out["yield"] = round(dps_ttm, 4), dps_ttm / price * 100.0
    if years_set := {int(rq[:4]) for r in div_rows if (rq := r.get("rq") or "")[:4].isdigit() and ed.parse_dps(r.get("plan") or "")}:
        y, n = max(years_set), 0
        while y in years_set:
            n, y = n + 1, y - 1
        out["years"] = n
    if (eps_ttm := (parent_ttm / shares) if (parent_ttm and shares) else None) and eps_ttm > 0:
        out["payout"] = dps_ttm / eps_ttm * 100.0
    p = out["payout"]
    payout_s = None if p is None else (100.0 if 30 <= p <= 70 else max(0.0, (p if p < 30 else 100.0 - p) / 30.0 * 100.0))
    out["value"] = round((0.5 * min(100.0, out["yield"] * 20.0) + 0.3 * min(100.0, (out["years"] or 0) * 10.0) + (0.2 * payout_s if payout_s is not None else 0.0)) / (1.0 if payout_s is not None else 0.8), 2)
    return out
def _fin_health_and_mine(lyb: List[Tuple[str, Dict[str, Any]]], zcf: List[Tuple[str, Dict[str, Any]]], nh: int, name: str, bank: Optional[Dict[str, Any]]) -> Tuple[Optional[float], Dict[str, Any], Optional[float], Dict[str, Any]]:
    fh, fh_raw = None, ({"bank": bank} if nh == 1 else {})
    if nh == 1 and bank:
        fh = _weighted_bands(((_band(bank.get("core_tier1"), 12.0, 6.0), 0.35), (_band(bank.get("capital"), 16.0, 8.0), 0.20),
                              (_band(bank.get("npl"), 1.0, 3.0, True), 0.25), (_band(bank.get("coverage"), 300.0, 100.0), 0.20)))
    elif nh == 0 and zcf and lyb:
        b, i = zcf[-1][1], lyb[-1][1]
        assets, liab, profit, interest = b.get("T039"), b.get("T062"), i.get("T026"), i.get("T065")
        debt = (liab / assets * 100.0) if (assets and liab is not None) else None
        ib = ((b.get("T040") or 0) + (b.get("T054") or 0) + (b.get("T055") or 0)) / assets * 100.0 if assets else None
        cov = ((profit + interest) / interest) if (profit is not None and interest and interest > 0) else None
        fh = _weighted_bands(((_band(debt, 30.0, 100.0, True), 0.40), (_band(ib, 5.0, 50.0, True), 0.35), (_band(cov, 10.0, 0.0), 0.25)))
        fh_raw = {"debt": debt, "ib": ib, "coverage": cov} if fh is None else {"debt": _r(debt), "ib": _r(ib), "coverage": _r(cov)}
    if not zcf:
        return fh, fh_raw, None, {}
    b = zcf[-1][1]
    gw_v, eq_v = (b.get("T109"), b.get("T099")) if nh == 1 else (b.get("T034"), b.get("T077"))
    gw = (gw_v / eq_v * 100.0) if (gw_v and eq_v) else None
    score, imp = 100.0 - (25 if gw is not None and gw >= 50 else 15 if gw is not None and gw >= 30 else 5 if gw is not None and gw >= 10 else 0), None
    if lyb and (ttm_imp := ed._ttm(ed._series(lyb, "T040"), lyb[-1][0])) is not None and (parent_ttm := ed._ttm(ed._series(lyb, "T051" if nh == 1 else "T030"), lyb[-1][0])) and parent_ttm > 0:
        imp = ttm_imp / parent_ttm * 100.0
        score -= 15 if imp >= 50 else (8 if imp >= 20 else 0)
    return fh, fh_raw, round(0.0 if is_st(name) else max(0.0, score), 2), {"goodwill": _r(gw), "impairment": _r(imp)}
def _fin_quality_and_margin(lyb: List[Tuple[str, Dict[str, Any]]], zcf: List[Tuple[str, Dict[str, Any]]], xjl: List[Tuple[str, Dict[str, Any]]], nh: int) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    roe_raw, profit_raw, stab = dict.fromkeys(("ttm", "avg5", "std5")), dict.fromkeys(("margin", "cash", "cv")), dict.fromkeys(("cagr", "cv"))
    margin_raw: Dict[str, Any] = {**dict.fromkeys(("kf_yoy", "rev_yoy", "ocf_yoy", "gmu_yoy", "roe_chg", "period")), "broker": (nh == 2), "base_neg": False, "narrowing": False, "turn_pos": False}
    if not lyb:
        return roe_raw, profit_raw, stab, margin_raw
    rq, rq_prev, rev_p, c010_s = lyb[-1][0], _prev_yr(lyb[-1][0]), ("T008" if nh == 1 else "T035"), ed._series(lyb, "cT010")
    eq_s = _pick_series(zcf, "T099" if nh == 1 else "T077", "T077" if nh == 1 else "T099", rq) if zcf else {}
    if zcf:
        roes = [v / e * 100.0 for yr in range(int(rq[:4]) - 1, int(rq[:4]) - 6, -1) if (v := c010_s.get(f"{yr}-12-31")) is not None and (e := eq_s.get(f"{yr}-12-31"))]
        roe_raw = {"ttm": _r(_roe_ttm_at(c010_s, eq_s, rq)), "avg5": _r(sum(roes) / 5) if len(roes) == 5 else None, "std5": _r(statistics.pstdev(roes)) if len(roes) == 5 else None}
    if xjl:
        c010, rev, ocf = ed._ttm(c010_s, rq), ed._ttm(_pick_series(lyb, rev_p, "T008", rq), rq), ed._ttm(_pick_series(xjl, "T017", "T033", rq), rq)
        yoy = [a / b - 1.0 for d in [r[0] for r in lyb if r[0] <= rq][-20:] if (a := _sq_val(c010_s, d)) is not None and (b := _sq_val(c010_s, _prev_yr(d))) not in (None, 0)]
        cv = (statistics.pstdev(yoy) / abs(statistics.mean(yoy))) if len(yoy) >= 2 and statistics.mean(yoy) else None
        profit_raw = {"margin": _r(c010 / rev * 100.0 if c010 is not None and rev else None), "cash": _r(ocf / c010 if ocf is not None and c010 else None, 3), "cv": _r(cv)}
    if len(ann := [r[1].get(rev_p) for r in [r for r in lyb if r[0].endswith("-12-31")][-4:]]) == 4 and all(v is not None and v > 0 for v in ann):
        g = [ann[i] / ann[i - 1] - 1.0 for i in range(1, 4)]
        stab = {"cagr": round((math.prod(1 + x for x in g) ** (1 / 3) - 1) * 100.0, 2), "cv": _r(statistics.pstdev(g) / abs(m)) if abs(m := sum(g) / 3.0) > 1e-9 else None}
    margin_raw["period"], lyb_m, xjl_m = rq, dict(lyb), dict(xjl)
    if rq_prev not in lyb_m:
        return roe_raw, profit_raw, stab, margin_raw
    rev_k = "T008" if (nh == 1 or lyb_m[rq].get("T035") is None) else "T035"
    gmu_k, ocf_k = ("T051" if lyb_m[rq].get("T051") is not None else "T030"), ("T017" if xjl_m.get(rq, {}).get("T017") is not None else "T033")
    yoy_m, sq_yoy = (lambda m, k: _pct_chg(m.get(rq, {}).get(k), m.get(rq_prev, {}).get(k))), (lambda k: _pct_chg(_sq_val(s := ed._series(lyb, k), rq), _sq_val(s, rq_prev)))
    roe_now, roe_prev = (_roe_ttm_at(c010_s, eq_s, rq), _roe_ttm_at(c010_s, eq_s, rq_prev)) if zcf else (None, None)
    if nh == 2:
        margin_raw.update(kf_yoy=_r(s if (s := sq_yoy("cT010")) is not None else yoy_m(lyb_m, "cT010")), gmu_yoy=_r(sq_yoy(gmu_k)),
                          rev_yoy=_r(s if (s := sq_yoy(rev_k)) is not None else yoy_m(lyb_m, rev_k)), roe_chg=_r(_pct_chg(roe_now, roe_prev)))
    else:
        kf_k = "cT010" if lyb_m[rq].get("cT010") is not None else gmu_k
        kf_now, kf_prev = lyb_m[rq].get(kf_k), lyb_m[rq_prev].get(kf_k)
        base_neg, turn_pos = bool(kf_prev is not None and kf_prev <= 0), bool(kf_prev is not None and kf_prev <= 0 and kf_now is not None and kf_now > 0)
        margin_raw.update(kf_yoy=None if base_neg else _r(yoy_m(lyb_m, kf_k)), rev_yoy=_r(yoy_m(lyb_m, rev_k)),
                          ocf_yoy=_r(yoy_m(xjl_m, ocf_k)) if rq_prev in xjl_m else None, roe_chg=_r(roe_now - roe_prev) if (roe_now is not None and roe_prev is not None) else None,
                          base_neg=base_neg, turn_pos=turn_pos, narrowing=bool(base_neg and not turn_pos and kf_now is not None and kf_prev is not None and kf_now > kf_prev))
    return roe_raw, profit_raw, stab, margin_raw
def prefilter_base(universe: Dict[str, Dict[str, Any]], first_date: Dict[str, str], quote_date8: str) -> List[str]:
    out, skipped = [], {"st": 0, "pe": 0, "mcap": 0, "age": 0}
    for ts, q in universe.items():
        if not (q.get("kind") or "").startswith("GP-A"):
            continue
        pe, first = (q.get("pe_dyn") if q.get("pe_dyn") is not None else q.get("pe")), first_date.get(ts)
        if reason := ("st" if is_st(q["name"]) else "pe" if (pe is None or not (0 < pe <= 25)) else
                      "mcap" if (q.get("mcap") is None or q["mcap"] < 200) else "age" if (first and days_between(first, quote_date8) < 365) else None):
            skipped[reason] += 1
        else:
            out.append(ts)
    out.sort()
    log(f"分支三底稿：{len(out)} 只（剔除 ST {skipped['st']} / PE {skipped['pe']} / 市值 {skipped['mcap']} / 上市不足1年 {skipped['age']}）")
    return out
def build_branch3(candidates: List[str], universe: Dict[str, Dict[str, Any]], cache: ed.EltCache, conn: sqlite3.Connection, quote_date8: str, args, div_map: Dict[str, float]) -> Dict[str, Any]:
    rows = []
    for ts in candidates:
        q, code6 = universe[ts], universe[ts]["code6"]
        st, (_, _, low_pct) = _pepb_stats(cache, code6, q.get("pe") if q.get("pe") is not None else q.get("pe_dyn"), q.get("pb")), _low_pct(conn, q, quote_date8)
        zone, act = calc.zone_of(temp := calc.temp_of(st["pe_pct"], float(args.emo), float(args.cap)))
        rows.append({"code": code6, "ts_code": ts, "name": q["name"], "market": market_of(code6), "quote_time": q.get("quote_time"),
                     "price": q.get("price"), "chg": q.get("chg"), "pe": q.get("pe_dyn") if q.get("pe_dyn") is not None else q.get("pe"),
                     "pb": q.get("pb"), "min_pb": _r(st["min_pb"], 4), "min_pb_date": st["min_pb_date"], "min_pb_price": _r(st["min_pb_price"]),
                     "pb_ratio": _r(st["pb_ratio"]), "min_pb_window": "10Y", "div": _r(div_map.get(ts)), "div_as_of": quote_date8,
                     "div_stale": False, "pe_pct": _r(st["pe_pct"]), "pe_n": st["pe_n"], "pe_window": st["pe_as_of"], "value_as_of": st["pe_as_of"],
                     "dist_low": _r(low_pct), "temp": temp, "zone": zone, "act": act, "mcap": q.get("mcap"),
                     "baby": None if low_pct is None else ("贴合婴儿底" if low_pct <= 10 else ("已脱离底部" if low_pct <= 25 else "已反弹"))})
    return {"as_of": universe[candidates[0]]["quote_time"] if candidates else None, "quote_date": quote_date8, "div_as_of": quote_date8,
            "div_stale": False, "value_window": "5Y 分位（eltdx 10Y 序列子集）", "min_pb_window": "10Y", "value_errors": 0, "count": len(rows),
            "value_as_of": max((r["value_as_of"] or "" for r in rows), default=None) or None,
            "filters": {"mcap_min": 200, "pe_max": 25, "div_min": 3, "list_years_min": 1}, "slider_default": {"emo": args.emo, "cap": args.cap}, "rows": rows}
def build_branch4(pool: List[str], universe: Dict[str, Dict[str, Any]], shares: Dict[str, float], cache: ed.EltCache, conn: sqlite3.Connection, quote_date8: str, quote_iso: str) -> Dict[str, Any]:
    rows = []
    for ts in pool:
        q, code6 = universe[ts], universe[ts]["code6"]
        st, (low, price, low_pct) = _pepb_stats(cache, code6, q.get("pe") if q.get("pe") is not None else q.get("pe_dyn"), q.get("pb")), _low_pct(conn, q, quote_date8)
        zcf_full = cache.get_finance(code6, "zcfzb")
        zcf, nh = [(rq, v) for rq, v, _ in zcf_full], (zcf_full[0][2] if zcf_full else 0)
        lyb, xjl = [(rq, v) for rq, v, _ in cache.get_finance(code6, "lyb")], [(rq, v) for rq, v, _ in cache.get_finance(code6, "xjllb")]
        div = _dividend_value(cache.get_dividend(code6), price, ed._ttm(ed._series(lyb, "T051" if nh == 1 else "T030"), lyb[-1][0]) if lyb else None, shares.get(ts), quote_iso)
        fh, fh_raw, mine, mine_raw = _fin_health_and_mine(lyb, zcf, nh, q["name"], cache.get_bank(code6) if nh == 1 else None)
        roe_raw, profit_raw, stab, mr = _fin_quality_and_margin(lyb, zcf, xjl, nh)
        dims: Dict[str, Optional[float]] = {
            **dict.fromkeys(calc.SCORE_WEIGHTS), "valuation": calc.valuation_score(st["pe_pct"], st["pb_pct"]), "dividend": div["value"],
            "financial_health": fh, "mine_risk": mine, "lowpoint": calc.lowpoint_score(low_pct),
            "roe": calc.roe_score(roe_raw["ttm"], roe_raw["avg5"], roe_raw["std5"], bank=(nh == 1)),
            "profit": calc.profit_score(profit_raw["margin"], profit_raw["cash"], profit_raw["cv"], bank=(nh == 1)),
            "margin": calc.margin_score(mr["kf_yoy"], mr["rev_yoy"], mr["ocf_yoy"], mr["roe_chg"], broker=bool(mr["broker"]), gmu_yoy=mr["gmu_yoy"], base_neg=bool(mr["base_neg"]), narrowing=bool(mr["narrowing"]), turn_pos=bool(mr["turn_pos"])),
            "stability": calc.stability_score(stab["cagr"], stab["cv"]),
        }
        avail_w = sum(calc.SCORE_WEIGHTS[k] for k, v in dims.items() if v is not None)
        partial, total = avail_w < 0.90, (calc.weighted_total(dims) if avail_w >= 0.30 else None)
        grade, action = (None, None) if partial else calc.grade_of(total)
        rows.append({"code": code6, "ts_code": ts, "name": q["name"], "score": total, "grade": grade, "action": action,
                     "stars": None if partial else calc.stars_of(total), "partial": partial, "dims": dims, "pct_from_low": low_pct,
                     "note": ("缺维，不出评级/五星/动作（分数仅作对账）" if partial and total is not None else ("有效权重不足 0.30，不出总分" if total is None else None)),
                     "raw": {"pe": st["pe"], "pb": st["pb"], "div": div["yield"], "roe": roe_raw["ttm"], "roe_avg5": roe_raw["avg5"], "roe_std5": roe_raw["std5"],
                             "net_margin": profit_raw["margin"], "cash": profit_raw["cash"], "q_cv": profit_raw["cv"], "margin_detail": mr, "mcap": q.get("mcap"),
                             "report_date": max((r[0] for r in lyb), default=None), "pe_pct": _r(st["pe_pct"]), "pb_pct": _r(st["pb_pct"]), "pe_n": st["pe_n"], "pb_n": st["pb_n"],
                             "min_pb_window": "10Y", "year_low": _r(low), "price": _r(price), "dps_ttm": div["dps_ttm"], "years": div["years"], "payout": _r(div["payout"]),
                             "cagr": stab["cagr"], "cv": stab["cv"], "fh": fh_raw, "mine": mine_raw}})
    rows.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), r["code"]))
    periods = Counter(rd for r in rows if (rd := r["raw"].get("report_date")))
    return {"as_of": quote_date8, "version": "v2.0", "weights": calc.SCORE_WEIGHTS, "weights_sum": calc.SCORE_WEIGHTS_SUM,
            "dims": [{"key": k, "label": label, "weight": w} for k, label, w in calc.SCORE_DIMS], "missing_dims": [], "missing_reasons": {}, "missing_note": None,
            "weights_note": f"v2.0 九维权重合计 {calc.SCORE_WEIGHTS_SUM}（原样，不归一成 100%）；总分 = Σ(value×weight)/Σweight。",
            "mapping_note": "valuation：腾讯动态 PE/腾讯 PB 作当前值 + eltdx 5Y 分位；lowpoint：kline+factor 前复权 250 日最低；dividend：TTM 派息/现价 + 连续年数 + TTM派息/每股收益；financial_health：银行四项/一般三项；mine_risk：商誉/减值/ST 扣分制；roe/profit/margin：全部由 eltdx 三大报表（lyb/xjllb/zcfzb）直接计算，其中盈利边际变化按通用累计同比（35%扣非+30%营收+20%现金流+15%ROE变动）与券商单季差分同比（30%单季扣非+25%单季归母+25%单季营收+20%ROE同比）双口径实现；stability：原站 123 样本反解分段线性（max 残差 0.34）。",
            "version_note": "原站页面文案仍写 v1.1，服务端 /api/score 返回 score_version=v2.0；本卡已实现 v2.0 全部九维。",
            "bank_note": "原站 600036「核心一级资本 16.89%」实为一级资本充足率；本站按通达信银行专项真值 14.39% 计算（拨备覆盖 391.73%，研报口径 389.39% 仅并列备注）。",
            "pool_note": f"评分池 = 分支三候选 + 自选池/持仓 + 10 只基准样本，共 {len(rows)} 只；不是全市场。",
            "report_latest": max(periods, key=periods.get) if periods else None, "report_max": max(periods) if periods else None,
            "partial": False, "available_dims": [k for k, _, _ in calc.SCORE_DIMS], "available_weight": calc.SCORE_WEIGHTS_SUM, "count": len(rows), "rows": rows}
def main(argv: Optional[Sequence[str]] = None) -> int:
    global DISABLE_HTTP_CACHE, DB_PATH, OUT_DIR, HTTP_CACHE_DIR
    ap = argparse.ArgumentParser(description="大霄观测产物生成")
    for f in ("--fast", "--skip-eltdx", "--full", "--retry-failed", "--no-cache", "--index-only"):
        ap.add_argument(f, action="store_true")
    for f, kw in (("--data-dir", {}), ("--panel-dir", {}), ("--out", {}), ("--date", {}), ("--limit", {"type": int, "default": 0}),
                  ("--interval", {"type": float, "default": DEFAULT_INTERVAL}), ("--emo", {"type": float, "default": 75.0}), ("--cap", {"type": float, "default": 10.0}), ("--keep", {"type": int, "default": 20})):
        ap.add_argument(f, **kw)
    args = ap.parse_args(argv)
    DISABLE_HTTP_CACHE = bool(args.no_cache)
    if args.data_dir:
        dd = resolve_path(args.data_dir, DB_PATH.parent)
        DB_PATH, OUT_DIR = dd / "track_pool.db", (OUT_DIR if args.out else dd / "panel_v2/daxiao")
    OUT_DIR = resolve_path(args.out, OUT_DIR) if args.out else OUT_DIR
    HTTP_CACHE_DIR = OUT_DIR / "cache/http"
    for d in (OUT_DIR / "hist", OUT_DIR / "cache"):
        d.mkdir(parents=True, exist_ok=True)
    run_date8, t0, t0_mono = args.date or today_d8(), time.perf_counter(), time.monotonic()
    log("1/7 沪深300日线（eltdx 主源 / 东财兜底）")
    bars = fetch_hs300()
    log(f"     {bars['dates'][0]} → {bars['dates'][-1]}，{len(bars['dates'])} 根（{bars.get('source') or 'eltdx'}）\n2/7 指数 PE/点位（{len(INDEX_DEFS)} 只：中证 + 深市/蛋卷）")
    target_iso = fmt_d10(run_date8)
    csi = fetch_all_indices(target_iso=target_iso, target_trade=(tt := target_iso in bars["dates"]), attempts=(2 if args.index_only else 1) if tt else 1, no_cache=bool(args.no_cache))
    if "000300" not in csi:
        return (log("中证 000300 不可用：终止"), 2)[1]
    b1, b2 = build_branch1(bars, csi["000300"]), build_branch2(csi, csi["000300"]["pe"][-1][0] if csi["000300"].get("pe") else csi["000300"]["dates"][-1], target_iso)
    macro_doc = jzz_macro.fetch_macro(OUT_DIR / "cache", force=bool(args.no_cache))
    log(f"     宏观经济 {macro_doc.get('count', 0)} 项指标，最新期 {macro_doc.get('as_of')}")
    base_src = {"branch1_price": "东财 push2his 沪深300 日线（http）", "branch1_pe": "中证 index-perf（peg 字段，2012 起）", "macro": "国家统计局 (data.stats.gov.cn) 20 项核心指标"}
    mk_art = lambda fetch, sources, b3, b4: {"schema": 1, "plugin": "daxiao", "generated_at": now_str(), "run_date": run_date8, "duration_s": round(time.perf_counter() - t0, 1),
                                             "fetch": fetch, "sources": sources, "branch1": b1, "branch2": b2, "branch3": b3, "branch4": b4, "macro": macro_doc}
    latest_path = OUT_DIR / "daxiao_latest.json"
    if args.fast or args.index_only:
        if args.index_only and not latest_path.is_file():
            return (log("--index-only：没有现成产物，先跑全量"), 3)[1]
        old = read_json(latest_path, {}) or {}
        if args.index_only:
            old.update(generated_at=now_str(), run_date=run_date8, duration_s=round(time.perf_counter() - t0, 1), branch1=b1, branch2=b2, macro=macro_doc)
            write_outputs(old, run_date8, args.keep)
        else:
            prev_b3 = old["branch3"] if isinstance(old.get("branch3"), dict) and old["branch3"].get("rows") else {"as_of": target_iso, "count": 0, "rows": [], "note": "快速模式（已加载沪深300+14宽基指数+宏观20项；如需全市场蓝筹 F10 财报池请跑 --full）"}
            prev_b4 = old["branch4"] if isinstance(old.get("branch4"), dict) and old["branch4"].get("rows") else {"as_of": target_iso, "count": 0, "rows": []}
            write_outputs(mk_art({"ok": len(csi), "fail": 0, "stopped": False, "full": False, "fast": True}, {**base_src, "branch2_pe": "中证 index-perf + 蛋卷深市指数 PE"}, prev_b3, prev_b4), run_date8, args.keep)
        return 0
    if not DB_PATH.is_file():
        raise RuntimeError(f"本地库不存在：{DB_PATH}")
    log("3/7 腾讯全市场行情 & 4/7 本地库")
    with ro_connect(DB_PATH) as conn:
        latest_td, fund_n = conn.execute("select max(trade_date) from kline").fetchone()[0], conn.execute("select count(distinct ts_code) from fundamental").fetchone()[0]
        all_codes = [r[0] for r in conn.execute("select ts_code from kline where trade_date=?", (latest_td,))]
        first_date, shares = dict(conn.execute("select ts_code, min(trade_date) from kline group by ts_code")), dict(conn.execute("select ts_code, total_shares from float_anchor"))
    universe = fetch_tencent(all_codes)
    log(f"     行情 {len(universe)}/{len(all_codes)} 只，交易日 {latest_td} / 财报 {fund_n} 只")
    if not universe:
        return (log("腾讯行情全失败：终止"), 3)[1]
    quote_date8 = max((q.get("quote_date8") or "") for q in universe.values())
    log(f"5/7 分支一 {b1['as_of']} 温度 {b1['temp']} / 分支二 {b2['as_of']} 温度 {b2['rows'][0]['temp'] if b2['rows'] else None}")
    base = prefilter_base(universe, first_date, quote_date8)
    cache, client, conn2 = ed.EltCache(OUT_DIR / "cache/eltdx.sqlite"), ed.EltClient(interval=args.interval, timeout=3.0), ro_connect(DB_PATH)
    try:
        log("6/7 eltdx 取数（分支三股息率 → PE/PB 5Y、分红、三大报表、银行专项）")
        if not (args.skip_eltdx or args.retry_failed or args.full) and cache.count_pepb_codes() < 20:
            return (log("缓存未播种（pepb codes < 20）：先手工跑 --full，链上只做增量"), 4)[1]
        todo, pool, div_map, fetch_info = _sync_eltdx(cache, client, args, base, universe, run_date8, fmt_d10(quote_date8), t0_mono + (3600.0 if args.full else ELT_BUDGET_S))
        b3, b4 = build_branch3(todo, universe, cache, conn2, quote_date8, args, div_map), build_branch4(pool, universe, shares, cache, conn2, quote_date8, fmt_d10(quote_date8))
        log(f"     分支三 {b3['count']} 行 / 分支四 {b4['count']} 只（有分 {sum(1 for r in b4['rows'] if r['score'] is not None)}）")
    finally:
        cache.close()
        conn2.close()
    tot = fetch_info["ok"] + fetch_info["fail"]
    write_outputs(mk_art({k: fetch_info[k] for k in ("ok", "fail", "stopped", "full", "budget_s")},
                         {**base_src, "branch2_pe": "中证 index-perf（peg 字段，2012 起）", "branch3_quote": "腾讯 qt.gtimg.cn",
                          "branch3_value": "eltdx stock_pepb_percentile（5Y）", "branch3_div": "eltdx dividend_financing（TTM 派息 / 现价，div_as_of=行情日）",
                          "branch4_value": "eltdx stock_pepb_percentile / finance_report / dividend_financing / 7709 文本 F10", "local_db": "data/track_pool.db（股本 / kline+factor / 财报）"},
                         b3, b4), run_date8, args.keep)
    return (log("eltdx 预算用尽或失败率过高：产物已写，链上告警"), 4)[1] if (fetch_info["stopped"] or (tot and fetch_info["fail"] > max(5, tot * 0.05))) else 0
if __name__ == "__main__":
    sys.exit(main())
