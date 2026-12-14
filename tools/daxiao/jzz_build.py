# -*- coding: utf-8 -*-
"""大霄观测 · 产物生成脚本（收盘链 `daxiao_obs` 步骤）。

入口：`python tools/jzz_build.py --date 20261120`（链里由 date_arg 传入）

数据源（2026-11-23 主人定：个股全部换 eltdx）：
- 沪深300 日线：东财 push2his（分支一的价格/均线/动量/成交热度）
- 指数 PE：中证 index-perf（分支一估值、分支二七行）
- 个股行情：腾讯 qt.gtimg.cn（现价/PE/PB/市值/最低价/行情时间）
- 个股 PE/PB 5Y：eltdx `stock_pepb_percentile`（分支三/四共用）
- 个股财报：eltdx `finance_report`（三大报表 T 编码）
- 个股分红：eltdx `dividend_financing`
- 银行四项：eltdx 7709 文本 F10【6.银行专项指标】
- 本地：`data/track_pool.db`（股息率快照、股本、kline+factor 前复权低点）

缓存：`data/panel_v2/daxiao/cache/eltdx.sqlite`
- 接口不支持增量，每次刷新整段拉回；`fetch_log` 保证同一天重跑不重复拉。
- 失败保留旧数据 + 记错误，页面该维标 missing（不拿旧值冒充新值）。

产物：`data/panel_v2/daxiao/daxiao_<date>.json` + `daxiao_latest.json`
（插件只读 `daxiao_latest.json`，自身不取数、不算指标）。
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import sqlite3
import ssl
import statistics
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

PROJECT = Path(__file__).resolve().parents[2]
WS = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else PROJECT.parents[1]
DB_PATH = WS / "data" / "track_pool.db"
_OUT_ROOT = (
    Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_OUT_DIR")
    else (WS / "data" / "panel_v2")
)
OUT_DIR = _OUT_ROOT / "daxiao"

sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app.plugins.daxiao import calc  # noqa: E402
import eltdx_data as ed  # noqa: E402
import jzz_macro  # noqa: E402

UA_EM = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
    "Accept": "*/*",
}
UA_CS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122 Safari/537.36",
    "Referer": "https://www.csindex.com.cn/",
}
UA_DJ = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Referer": "https://danjuanfunds.com/",
    "Accept": "application/json, text/plain, */*",
}

#: 指数相对位置清单：(code, name, cat, source, dj_code)
INDEX_DEFS: Tuple[Tuple[str, str, str, str, Optional[str]], ...] = (
    ("000001", "上证综指", "宽基", "csi", None),
    ("399001", "深证成指", "宽基", "sz_dj", "SZ399001"),
    ("399006", "创业板指", "双创", "sz_dj", "SZ399006"),
    ("000688", "科创50", "双创", "csi", None),
    ("931643", "科创创业50", "双创", "csi", None),
    ("000016", "上证50", "宽基", "csi", None),
    ("000300", "沪深300", "宽基", "csi", None),
    ("399330", "深证100", "宽基", "sz_dj", "SZ399330"),
    ("000905", "中证500", "宽基", "csi", None),
    ("000852", "中证1000", "宽基", "csi", None),
    ("932000", "中证2000", "宽基", "csi", None),
    ("000985", "中证全指", "宽基", "csi", None),
    ("899050", "北证50", "双创", "csi", None),
    ("000922", "中证红利", "风格", "csi", None),
)
INDICES: Tuple[Tuple[str, str], ...] = tuple((c, n) for c, n, _, _, _ in INDEX_DEFS)
GDP_RATIO: Dict[str, float] = {
    "上证综指": 55.0, "深证成指": 34.0, "上证50": 48.0, "沪深300": 50.0,
    "中证500": 25.0, "中证1000": 18.0, "中证全指": 75.0,
}
NEAR_MONTH_INDICES = {"000001", "000985", "899050"}
BENCHMARK_CODES = ("300750", "600000", "600036", "600519", "601318",
                   "601857", "601899", "000001", "000002", "002415")
DEFAULT_INTERVAL = 0.5
#: F10 重的部分（分红+三报表）最多拉多少只：主人定的「粗筛到 100 只以内」留余量
MAX_SCORE_POOL = 80
#: eltdx 取数软预算（秒，从进程启动 t0 起算）：留 240s 余量给 Step 7 汇总落盘；timeout 仍设 1200
ELT_BUDGET_S = 960
DISABLE_HTTP_CACHE = False


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


_DOMESTIC_DIRECT_HOSTS = (
    "csindex.com.cn",
    "danjuanfunds.com",
    "eastmoney.com",
    "gtimg.cn",
    "stats.gov.cn",
)


def _prefer_direct(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in _DOMESTIC_DIRECT_HOSTS)


def http_get(url: str, headers: Dict[str, str], timeout: float = 30.0, retries: int = 3) -> bytes:
    last: Optional[Exception] = None
    ctx = ssl._create_unverified_context()
    direct_opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ctx),
    )
    sys_opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))
    prefer_direct = _prefer_direct(url)
    for attempt in range(retries + 1):
        # 国内金融数据源优先直连，避免系统代理导致 503/超时；末次尝试回退系统代理兜底
        use_direct = prefer_direct and (attempt < retries or retries == 0)
        opener = direct_opener if use_direct else sys_opener
        try:
            req = urllib.request.Request(url, headers=headers)
            with opener.open(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < retries:
                code = getattr(exc, "code", None)
                wait_s = 1.2 * (attempt + 1) + (2.0 if code in (429, 502, 503, 504) else 0.0)
                time.sleep(wait_s)
    raise RuntimeError("%s 失败：%s: %s" % (url.split("?")[0], type(last).__name__, last))


def http_json(url: str, headers: Dict[str, str], timeout: float = 30.0, retries: int = 2) -> Any:
    raw = http_get(url, headers, timeout=timeout, retries=retries)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        if raw[:2] == b"\x1f\x8b":
            return json.loads(gzip.decompress(raw))
        raise


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def write_outputs(artifact: Dict[str, Any], run_date8: str, keep: int) -> Path:
    dated = OUT_DIR / "hist" / ("daxiao_%s.json" % run_date8)
    atomic_write_json(dated, artifact)
    atomic_write_json(OUT_DIR / "daxiao_latest.json", artifact)
    atomic_write_json(OUT_DIR / "latest.json", artifact)  # 兼容旧读取
    files = sorted((OUT_DIR / "hist").glob("daxiao_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[keep:]:
        try:
            old.unlink()
        except OSError:
            pass
    log("7/7 已写入 %s（%.1f KB，耗时 %.1fs）"
        % (OUT_DIR / "daxiao_latest.json", (OUT_DIR / "daxiao_latest.json").stat().st_size / 1024,
           artifact["duration_s"]))
    return OUT_DIR / "daxiao_latest.json"


HTTP_CACHE_DIR = OUT_DIR / "cache" / "http"


def cached_json(key: str, url: str, headers: Dict[str, str], max_age_s: float = 6 * 3600,
                force: bool = False, timeout: float = 30.0, retries: int = 2) -> Any:
    path = HTTP_CACHE_DIR / (key + ".json")
    if not (DISABLE_HTTP_CACHE or force) and path.is_file():
        try:
            if time.time() - path.stat().st_mtime < max_age_s:
                return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    doc = http_json(url, headers, timeout=timeout, retries=retries)
    atomic_write_json(path, doc)
    return doc


def _load_latest_http_cache(prefix: str) -> Tuple[Optional[Any], Optional[str]]:
    """查找 HTTP_CACHE_DIR 中最新的有效历史缓存（用于网络抖动时的诚实降级，绝不伪造当日日期）。"""
    if not HTTP_CACHE_DIR.is_dir():
        return None, None
    cands = sorted(HTTP_CACHE_DIR.glob(prefix + "*.json"), key=lambda p: (p.name, p.stat().st_mtime), reverse=True)
    for p in cands:
        try:
            if p.stat().st_size <= 2:
                continue
            doc = json.loads(p.read_text(encoding="utf-8"))
            if doc:
                tag = p.stem[len(prefix):] if p.stem.startswith(prefix) else ""
                return doc, (tag[:8] if len(tag) >= 8 and tag[:8].isdigit() else None)
        except (OSError, ValueError):
            continue
    return None, None


# ---------------------------------------------------------------- eltdx / 东财 / 中证指数

def _fetch_eltdx_index_kline(symbol: str, min_bars: int = 200) -> Optional[Dict[str, Any]]:
    """通过权威通道 eltdx 直拉指数日线（含 close 与 amount，规避东财 push2his 503/断连）。"""
    try:
        import eltdx  # noqa: PLC0415

        client = eltdx.Client()
        ser = client.bars.get(symbol, period="day", all_pages=True, page_size=800)
        bars = getattr(ser, "bars", None) or getattr(ser, "items", None) or []
        dates: List[str] = []
        closes: List[float] = []
        amounts: List[float] = []
        for b in bars:
            t = getattr(b, "time", None)
            c = getattr(b, "close", None)
            if t is None or c is None:
                continue
            d = t.strftime("%Y-%m-%d") if hasattr(t, "strftime") else str(t)[:10]
            dates.append(d)
            closes.append(float(c))
            amt = getattr(b, "amount", None)
            amounts.append(float(amt) if amt is not None else 0.0)
        if len(dates) >= min_bars:
            return {"dates": dates, "closes": closes, "amounts": amounts, "source": "eltdx"}
    except Exception as exc:  # noqa: BLE001
        log("  eltdx 指数日线 %s 失败（转备用源）：%s" % (symbol, exc))
    return None


def _fetch_tencent_index_kline(symbol: str, count: int = 800) -> Optional[Dict[str, Any]]:
    """腾讯日线兜底（供深市指数近 3 年点位位置使用，零东财依赖）。"""
    url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=%s,day,,,%d,qfq" % (symbol, count)
    try:
        doc = http_json(url, {"User-Agent": UA_EM["User-Agent"], "Referer": "https://gu.qq.com/"}, timeout=15.0, retries=1)
        item = ((doc or {}).get("data") or {}).get(symbol) or {}
        rows = item.get("qfqday") or item.get("day") or []
        dates, closes = [], []
        for r in rows:
            if isinstance(r, list) and len(r) >= 3:
                dates.append(str(r[0])[:10])
                closes.append(float(r[2]))
        if dates:
            return {"dates": dates, "closes": closes, "source": "tencent"}
    except Exception as exc:  # noqa: BLE001
        log("  腾讯指数日线 %s 失败：%s" % (symbol, exc))
    return None


def _parse_em_klines(doc: Any) -> Tuple[List[str], List[float], List[float], str]:
    data = (doc or {}).get("data") or {}
    klines = data.get("klines") or []
    dates, closes, amounts = [], [], []
    for line in klines:
        p = line.split(",")
        if len(p) < 7:
            continue
        dates.append(p[0])
        closes.append(float(p[2]))
        amounts.append(float(p[6]))
    return dates, closes, amounts, (data.get("name") or "沪深300")


def fetch_hs300() -> Dict[str, Any]:
    """沪深300 日线（点位+成交额）：优先 eltdx 直连，其次东财 push2his，末位历史缓存。"""
    end = datetime.now().strftime("%Y%m%d")
    eltdx_cache = HTTP_CACHE_DIR / ("hs300_eltdx_%s.json" % end)
    if not DISABLE_HTTP_CACHE and eltdx_cache.is_file():
        try:
            if time.time() - eltdx_cache.stat().st_mtime < 600:
                cached = json.loads(eltdx_cache.read_text(encoding="utf-8"))
                if len(cached.get("dates") or []) >= 800:
                    return cached
        except (OSError, ValueError):
            pass

    res = _fetch_eltdx_index_kline("sh000300", min_bars=800)
    if res:
        out = {"name": "沪深300", "dates": res["dates"], "closes": res["closes"],
               "amounts": res["amounts"], "source": "eltdx"}
        atomic_write_json(eltdx_cache, out)
        return out

    qs = {"secid": "1.000300", "ut": "fa5fd1943c7b386f172d6893dbfba10b",
          "fields1": "f1,f2,f3,f4,f5,f6", "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
          "klt": "101", "fqt": "1", "end": "20500101", "lmt": "8000"}
    url = "http://push2his.eastmoney.com/api/qt/stock/kline/get?" + urllib.parse.urlencode(qs)
    try:
        doc = cached_json("hs300_%s" % end, url, UA_EM, max_age_s=600)
        dates, closes, amounts, name = _parse_em_klines(doc)
        if len(dates) >= 800:
            return {"name": name, "dates": dates, "closes": closes, "amounts": amounts, "source": "eastmoney"}
    except Exception as exc:  # noqa: BLE001
        log("  东财沪深300日线失败（尝试缓存兜底）：%s" % exc)

    for prefix in ("hs300_eltdx_", "hs300_"):
        doc, tag = _load_latest_http_cache(prefix)
        if not doc:
            continue
        if prefix == "hs300_eltdx_" and len(doc.get("dates") or []) >= 800:
            log("  沪深300日线回退至 %s eltdx 缓存" % (tag or "历史"))
            return doc
        dates, closes, amounts, name = _parse_em_klines(doc)
        if len(dates) >= 800:
            log("  沪深300日线回退至 %s 东财缓存" % (tag or "历史"))
            return {"name": name, "dates": dates, "closes": closes, "amounts": amounts, "source": "cache"}
    raise RuntimeError("沪深300日线不可用（eltdx、东财及本地缓存均失败）")


def _parse_csi_doc(code: str, doc: Any) -> Dict[str, Any]:
    rows = (doc or {}).get("data") or []
    dates: List[str] = []
    closes: List[Optional[float]] = []
    pe_pairs: List[Tuple[str, float]] = []
    for r in rows:
        d = str(r.get("tradeDate") or "")
        if len(d) == 8 and d.isdigit():
            d = "%s-%s-%s" % (d[:4], d[4:6], d[6:])
        if not d:
            continue
        dates.append(d)
        closes.append(None if r.get("close") is None else float(r.get("close")))
        peg = r.get("peg")
        if peg is not None:
            try:
                pe_pairs.append((d, float(peg)))
            except (TypeError, ValueError):
                pass
    if not dates:
        raise RuntimeError("中证 %s 返回空序列" % code)
    return {"code": code, "dates": dates, "closes": closes, "pe": pe_pairs}


def fetch_csi(code: str, start: str = "20120101", force: bool = False,
              timeout: float = 30.0, retries: int = 2) -> Dict[str, Any]:
    end = datetime.now().strftime("%Y%m%d")
    url = ("https://www.csindex.com.cn/csindex-home/perf/index-perf?indexCode=%s&startDate=%s&endDate=%s"
           % (code, start, end))
    doc = cached_json("csi_%s_%s" % (code, end), url, UA_CS, max_age_s=600, force=force,
                      timeout=timeout, retries=retries)
    return _parse_csi_doc(code, doc)


def _fetch_csi_cached_fallback(code: str) -> Optional[Dict[str, Any]]:
    doc, _ = _load_latest_http_cache("csi_%s_" % code)
    if not doc:
        return None
    try:
        parsed = _parse_csi_doc(code, doc)
        parsed["stale_cache"] = True
        return parsed
    except RuntimeError:
        return None


def _parse_dj_pe_doc(pdoc: Any) -> Dict[str, float]:
    eva_rows = ((pdoc or {}).get("data") or {}).get("index_eva_pe_growths") or []
    pe_map: Dict[str, float] = {}
    for r in eva_rows:
        ts = r.get("ts")
        pe = r.get("pe")
        if ts is None or pe is None:
            continue
        dt = datetime.utcfromtimestamp(float(ts) / 1000.0 + 8 * 3600).strftime("%Y-%m-%d")
        pe_map[dt] = float(pe)
    return pe_map


def fetch_sz_index(code: str, dj_code: str, force: bool = False,
                   timeout: float = 30.0, retries: int = 2) -> Dict[str, Any]:
    """深市指数（创业板指/深证成指/深证100）：eltdx 主日线（腾讯/东财兜底）+ 蛋卷 10Y PE 历史序列。"""
    end = datetime.now().strftime("%Y%m%d")
    dates: List[str] = []
    closes: List[Optional[float]] = []
    stale_cache = False

    # 1. 日线点位：优先权威 eltdx（避开东财 push2his 503），失败依次退腾讯 -> 东财 -> 历史缓存
    ek = _fetch_eltdx_index_kline("sz" + code, min_bars=120)
    if ek:
        dates = ek["dates"][-2500:]
        closes = [float(x) for x in ek["closes"][-2500:]]
    else:
        tk = _fetch_tencent_index_kline("sz" + code, count=800)
        if tk:
            dates = tk["dates"]
            closes = [float(x) for x in tk["closes"]]
        else:
            qs = {
                "secid": "0." + code,
                "ut": "fa5fd1943c7b386f172d6893dbfba10b",
                "fields1": "f1,f2,f3,f4,f5,f6",
                "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
                "klt": "101", "fqt": "1", "end": "20500101", "lmt": "2500",
            }
            kline_url = "http://push2his.eastmoney.com/api/qt/stock/kline/get?" + urllib.parse.urlencode(qs)
            try:
                kdoc = cached_json("idx_kline_%s_%s" % (code, end), kline_url, UA_EM, max_age_s=600, force=force,
                                   timeout=timeout, retries=retries)
                klines = ((kdoc or {}).get("data") or {}).get("klines") or []
                for line in klines:
                    p = line.split(",")
                    if len(p) >= 3:
                        dates.append(p[0])
                        closes.append(float(p[2]))
            except Exception as exc:  # noqa: BLE001
                kdoc, _ = _load_latest_http_cache("idx_kline_%s_" % code)
                if kdoc:
                    for line in ((kdoc or {}).get("data") or {}).get("klines") or []:
                        p = line.split(",")
                        if len(p) >= 3:
                            dates.append(p[0])
                            closes.append(float(p[2]))
                    stale_cache = True
                else:
                    raise RuntimeError("深市指数 %s 日线空：%s" % (code, exc)) from exc
    if not dates:
        raise RuntimeError("深市指数 %s 日线空" % code)

    # 2. 蛋卷 10Y PE 历史序列（直连优先，失败时诚实回退历史缓存并标 stale_cache）
    pe_url = "https://danjuanfunds.com/djapi/index_eva/pe_history/%s?day=all" % dj_code
    try:
        pdoc = cached_json("dj_pe_%s_%s" % (dj_code, end), pe_url, UA_DJ, max_age_s=3600, force=force,
                           timeout=timeout, retries=retries)
    except Exception as exc:  # noqa: BLE001
        pdoc, _ = _load_latest_http_cache("dj_pe_%s_" % dj_code)
        if not pdoc:
            raise RuntimeError("蛋卷 PE %s 失败且无本地缓存：%s" % (dj_code, exc)) from exc
        stale_cache = True
    pe_map = _parse_dj_pe_doc(pdoc)

    # 合入蛋卷当日估值快照，保证最新交易日 PE 不滞后周频点
    try:
        dj_list = cached_json("dj_eva_list_%s" % end, "https://danjuanfunds.com/djapi/index_eva/dj", UA_DJ,
                              max_age_s=1800, force=force, timeout=timeout, retries=1)
        for it in ((dj_list or {}).get("data") or {}).get("items") or []:
            if it.get("index_code") == dj_code and it.get("pe"):
                ts = it.get("ts")
                dt = (datetime.utcfromtimestamp(float(ts) / 1000.0 + 8 * 3600).strftime("%Y-%m-%d")
                      if ts else dates[-1])
                snap_dt = dates[-1] if dt >= dates[-1] else dt
                pe_map[snap_dt] = float(it["pe"])
                break
    except Exception:  # noqa: BLE001
        pass

    pe_pairs = sorted((d, v) for d, v in pe_map.items() if v > 0)
    out: Dict[str, Any] = {"code": code, "dates": dates, "closes": closes, "pe": pe_pairs}
    if stale_cache:
        out["stale_cache"] = True
    return out


def fetch_all_indices(target_iso: str, target_trade: bool, attempts: int = 1,
                      no_cache: bool = False, retry_wait_s: float = 60.0,
                      rescue_wait_s: float = 2.5) -> Dict[str, Dict[str, Any]]:
    """拉取 14 只核心指数：绝不清空已成功项 + 失败项自动二次补捞 + 最终仅对持续失败项诚实回退历史缓存。"""
    csi: Dict[str, Dict[str, Any]] = {}
    for attempt in range(1, max(1, attempts) + 1):
        if attempt > 1:
            log("     中证当日未发布，%.0fs 后重试（%d/%d）" % (retry_wait_s, attempt, attempts))
            time.sleep(retry_wait_s)
        failed_defs: List[Tuple[str, str, str, str, Optional[str]]] = []
        for item in INDEX_DEFS:
            code, name, cat, src, dj_code = item
            existing = csi.get(code)
            if attempt > 1 and existing and not existing.get("stale_cache"):
                ex_last = existing["pe"][-1][0] if existing.get("pe") else None
                if ex_last == target_iso:
                    continue
            try:
                if src == "sz_dj" and dj_code:
                    csi[code] = fetch_sz_index(code, dj_code, force=(attempt > 1 or no_cache))
                else:
                    csi[code] = fetch_csi(code, force=(attempt > 1 or no_cache))
                tag = " [缓存]" if csi[code].get("stale_cache") else ""
                log("     %s %s(%s)  %d 行 / PE %d 个 / 末 %s%s"
                    % (code, name, cat, len(csi[code]["dates"]), len(csi[code]["pe"]),
                       csi[code]["pe"][-1][0] if csi[code]["pe"] else "—", tag))
            except RuntimeError as exc:
                log("     %s %s 失败（纳入补捞队列）：%s" % (code, name, exc))
                failed_defs.append(item)
            time.sleep(0.25)

        if failed_defs:
            log("     补捞本轮失败的 %d 只指数（冷却 %.1fs）" % (len(failed_defs), rescue_wait_s))
            time.sleep(rescue_wait_s)
            for code, name, cat, src, dj_code in failed_defs:
                try:
                    if src == "sz_dj" and dj_code:
                        csi[code] = fetch_sz_index(code, dj_code, force=True, timeout=35.0, retries=3)
                    else:
                        csi[code] = fetch_csi(code, force=True, timeout=35.0, retries=3)
                    log("     [补捞成功] %s %s(%s)  末 %s"
                        % (code, name, cat, csi[code]["pe"][-1][0] if csi[code]["pe"] else "—"))
                except RuntimeError as exc:
                    fb = _fetch_csi_cached_fallback(code) if src != "sz_dj" else None
                    if fb and code not in csi:
                        csi[code] = fb
                        log("     [缓存兜底] %s %s(%s)  实时失败，暂沿用 %s 缓存"
                            % (code, name, cat, fb["pe"][-1][0] if fb.get("pe") else "—"))
                    else:
                        log("     [补捞失败] %s %s：%s" % (code, name, exc))
                time.sleep(0.6)

        last_pe = csi.get("000300", {}).get("pe", [])
        last_pe = last_pe[-1][0] if last_pe else None
        if last_pe == target_iso:
            log("     中证 000300 末日 %s = 目标交易日" % last_pe)
            break
        log("     中证 000300 末日 %s ≠ 目标 %s（第 %d/%d 次）" % (last_pe, target_iso, attempt, attempts))
        if not target_trade:
            log("     目标日无沪深300日线（非交易日），不重试")
            break
    return csi


# ---------------------------------------------------------------- 腾讯行情

def ts_to_tencent(ts_code: str) -> Optional[str]:
    code, _, exch = ts_code.partition(".")
    prefix = {"SH": "sh", "SZ": "sz", "BJ": "bj"}.get(exch.upper())
    return (prefix + code) if prefix else None


def _f(v: Any) -> Optional[float]:
    try:
        if v is None or v == "" or v == "-":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def fetch_tencent(ts_codes: Sequence[str], batch: int = 60) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    codes = [c for c in ts_codes if ts_to_tencent(c)]
    total = math.ceil(len(codes) / batch)
    for i in range(0, len(codes), batch):
        chunk = codes[i:i + batch]
        q = ",".join(ts_to_tencent(c) for c in chunk)
        try:
            raw = http_get("https://qt.gtimg.cn/q=" + q,
                           {"User-Agent": UA_EM["User-Agent"], "Referer": "https://gu.qq.com/"}, timeout=20)
        except RuntimeError as exc:
            log("  腾讯行情批次 %d/%d 失败：%s" % (i // batch + 1, total, exc))
            time.sleep(0.4)
            continue
        text = raw.decode("gbk", "replace")
        by_tencent = {ts_to_tencent(c): c for c in chunk}
        for line in text.strip().split(";"):
            line = line.strip()
            if not line or '="' not in line:
                continue
            head, _, val = line.partition('="')
            key = head.replace("v_", "").strip()
            ts_code = by_tencent.get(key)
            if not ts_code:
                continue
            p = val.rstrip('"').split("~")
            if len(p) < 62:
                continue
            out[ts_code] = {
                "ts_code": ts_code, "name": p[1], "code6": p[2],
                "price": _f(p[3]), "prev_close": _f(p[4]),
                "quote_time": _fmt_quote_time(p[30]), "quote_date8": (p[30] or "")[:8],
                "chg": _f(p[32]), "low": _f(p[34]),
                "pe": _f(p[39]), "pe_dyn": _f(p[52]) if len(p) > 52 else None,
                "pe_static": _f(p[53]) if len(p) > 53 else None,
                "float_mcap": _f(p[44]), "mcap": _f(p[45]),
                "pb": _f(p[46]), "kind": p[61] if len(p) > 61 else "",
            }
        time.sleep(0.15)
    return out


def _fmt_quote_time(s: str) -> Optional[str]:
    s = (s or "").strip()
    if len(s) < 14:
        return None
    return "%s-%s-%s %s:%s" % (s[0:4], s[4:6], s[6:8], s[8:10], s[10:12])


# ---------------------------------------------------------------- 本地库

def load_local_db() -> Dict[str, Any]:
    if not DB_PATH.is_file():
        raise RuntimeError("本地库不存在：%s" % DB_PATH)
    conn = sqlite3.connect("file:%s?mode=ro" % DB_PATH.as_posix(), uri=True)
    try:
        extra = {}
        for ts, td, div, spe, block, ytd in conn.execute(
                "select ts_code, trade_date, div_yield, static_pe_ttm, block_code, chg_ytd from fundamental_extra"):
            extra[ts] = {"trade_date": td, "div_yield": div, "static_pe_ttm": spe,
                         "block_code": block, "chg_ytd": ytd}
        fund_latest, fund_hist = {}, {}
        for ts, rd, roe, ng, rg, gm in conn.execute(
                "select ts_code, report_date, roe, net_growth, rev_growth, gross_margin from fundamental order by report_date"):
            row = {"report_date": rd, "roe": roe, "net_growth": ng, "rev_growth": rg, "gross_margin": gm}
            fund_latest[ts] = row
            fund_hist.setdefault(ts, []).append(row)
        first_date = {ts: d for ts, d in conn.execute("select ts_code, min(trade_date) from kline group by ts_code")}
        shares = {ts: s for ts, s in conn.execute("select ts_code, total_shares from float_anchor")}
    finally:
        conn.close()
    div_dates = [v["trade_date"] for v in extra.values() if v.get("trade_date")]
    return {"extra": extra, "fund_latest": fund_latest, "fund_hist": fund_hist,
            "first_date": first_date, "shares": shares,
            "div_as_of": max(div_dates) if div_dates else None}


def market_of(code6: str) -> str:
    if code6.startswith(("600", "601", "603", "605")):
        return "沪市主板"
    if code6.startswith(("688", "689")):
        return "科创板"
    if code6.startswith(("300", "301", "302")):
        return "创业板"
    if code6.startswith(("000", "001", "002", "003")):
        return "深市主板"
    if code6.startswith(("4", "8", "92")):
        return "北交所"
    return "其他"


def is_st(name: str) -> bool:
    n = name or ""
    return ("ST" in n.upper()) or ("退" in n)


def days_between(d8: str, d8b: str) -> int:
    try:
        a = datetime.strptime(d8[:8], "%Y%m%d")
        b = datetime.strptime(d8b[:8], "%Y%m%d")
        return (b - a).days
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------- 分支一/二

def build_branch1(bars: Dict[str, Any], csi_300: Dict[str, Any]) -> Dict[str, Any]:
    b1 = calc.build_branch1(bars["dates"], bars["closes"], bars["amounts"], csi_300["pe"])
    pe_last = csi_300["pe"][-1][0] if csi_300.get("pe") else None
    b1.update({
        "index_name": bars["name"],
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "zone": calc.zone_of(b1["temp"])[0],
        "act": calc.zone_of(b1["temp"])[1],
        "pe_as_of": pe_last,
        "pe_stale": bool(pe_last and b1.get("as_of") and pe_last != b1["as_of"]),
        "pe_gap_days": days_between((pe_last or "").replace("-", ""), (b1.get("as_of") or "").replace("-", "")),
        "method": "价格位置 30% + 均线偏离 20% + 中期动量 15% + 估值位置 25% + 成交热度 10%；每项 0–100 加权求和",
        "valuation_window": "中证 index-perf 的 PE（peg 字段）自 2012-01-01 起",
        "notes": [
            "PE 分位窗口：中证口径 2012 起，原站为乐咕 2005 起，窗口不同分位不可直接对比。",
            "价格/均线/动量/成交额来自东财沪深300 日线（前复权）。",
        ],
    })
    return b1


def build_branch2(csi: Dict[str, Dict[str, Any]], as_of: str, target: Optional[str] = None) -> Dict[str, Any]:
    rows = []
    for code, name, cat, src, _ in INDEX_DEFS:
        series = csi.get(code)
        if not series or not series.get("pe"):
            rows.append({
                "code": code, "name": name, "type": cat,
                "close": None, "chg_20d": None, "price_pct": None, "price_n": 0,
                "pe": None, "pe_pct": None, "gdp": GDP_RATIO.get(name),
                "sig": {"cap": "持平", "hj": "不动", "sb": "不动", "emo": "中性"},
                "temp": None, "zone": None, "act": None, "one": None,
                "pe_window": None, "pe_window_type": None, "pe_n": 0, "note": "指数估值序列不可用",
            })
            continue
        closes_valid = [float(c) for c in (series.get("closes") or []) if c is not None]
        close_now = round(closes_valid[-1], 2) if closes_valid else None
        chg_20d = (round((closes_valid[-1] / closes_valid[-21] - 1.0) * 100.0, 2)
                   if len(closes_valid) > 21 and closes_valid[-21] else None)
        win_c = closes_valid[-750:]
        price_pct: Optional[float] = None
        if len(win_c) >= 20:
            lo_c, hi_c = min(win_c), max(win_c)
            if hi_c > lo_c:
                price_pct = round((win_c[-1] - lo_c) / (hi_c - lo_c) * 100.0, 2)

        pe_vals = [p for _, p in series["pe"]]
        pe_now = pe_vals[-1]
        if len(pe_vals) < 60:
            window_vals = pe_vals
            pct = calc.pct_rank(window_vals, pe_now)
            window_type = "近1月"
            window_start = series["pe"][0][0]
        else:
            window_vals = pe_vals
            pct = calc.pct_rank(window_vals, pe_now)
            start_yr = series["pe"][0][0][:4]
            window_type = ("%s起" % start_yr) if start_yr.isdigit() else "全历史"
            window_start = series["pe"][0][0]
        cap, hj, sb, emo = calc.entry_signals_from_pct(pct)
        cap_temp = (calc.CAP_MAP[cap] + calc.CAP_MAP[hj] + calc.CAP_MAP[sb]) / 3.0
        temp = calc.temp_of(pct, calc.EMO_MAP[emo], cap_temp)
        zone, act = calc.zone_of(temp)
        pe_as_of = series["pe"][-1][0] if series.get("pe") else None
        is_stale_cache = bool(series.get("stale_cache"))
        row: Dict[str, Any] = {
            "code": code, "name": name, "type": cat,
            "close": close_now, "chg_20d": chg_20d,
            "price_pct": price_pct, "price_n": len(win_c),
            "pe": round(pe_now, 2),
            "pe_pct": None if pct is None else round(pct, 2),
            "gdp": GDP_RATIO.get(name),
            "sig": {"cap": cap, "hj": hj, "sb": sb, "emo": emo},
            "temp": temp, "zone": zone, "act": act, "one": calc.one_liner(temp),
            "pe_window": window_start, "pe_window_type": window_type,
            "pe_n": len(window_vals),
            "pe_as_of": pe_as_of,
            "pe_source": "蛋卷估值" if src == "sz_dj" else "中证指数",
        }
        if is_stale_cache:
            row["stale_cache"] = True
            row["note"] = "当日抓取超时，暂沿用 %s 缓存" % (pe_as_of or "历史")
        rows.append(row)
    return {
        "as_of": as_of,
        "pe_as_of": csi.get("000300", {}).get("pe", [])[-1][0] if csi.get("000300", {}).get("pe") else None,
        "source_note": ("中证当日未发布（最新 %s），不是本地抓取失败" % as_of if target and as_of != target else None),
        "rows": rows,
        "window_note": "覆盖宽基/双创/风格 14 只核心指数；点位位置为近 3 年（750 交易日）收盘价区间分位；PE 分位基于各自全量可用历史（中证 2012 起或指数发布以来，深市指数由蛋卷 10Y 估值历史+当期快照补齐）。",
        "signal_note": "定性信号由该指数自身 PE 分位自动派生（≤45 增持/入场/偏冷，≤65 持平/不动/中性，>65 减持/偏热）；默认只读自动展示，可切至沙盘试算模式手改。",
    }


# ---------------------------------------------------------------- eltdx 数据准备

def _pool_codes(universe: Dict[str, Dict[str, Any]], local: Dict[str, Any], b3_rows: List[Dict[str, Any]]) -> List[str]:
    by_code6 = {q["code6"]: ts for ts, q in universe.items() if q.get("code6")}
    pool: List[str] = [r["ts_code"] for r in b3_rows if r.get("ts_code") in universe]
    for c6 in BENCHMARK_CODES:
        ts = by_code6.get(c6)
        if ts and ts in universe:
            pool.append(ts)
    conn = sqlite3.connect("file:%s?mode=ro" % DB_PATH.as_posix(), uri=True)
    try:
        for (ts,) in conn.execute("select ts_code from pool where status='active'"):
            if ts in universe:
                pool.append(ts)
        for (ts,) in conn.execute("select ts_code from holdings"):
            if ts in universe:
                pool.append(ts)
    finally:
        conn.close()
    seen = set()
    pool = [x for x in pool if not (x in seen or seen.add(x))]
    # F10 重的部分（分红+三报表）压在 80 只以内：基准/自选/持仓优先，其余按市值取前若干
    if len(pool) > MAX_SCORE_POOL:
        pri = set()
        for c6 in BENCHMARK_CODES:
            if by_code6.get(c6) in universe:
                pri.add(by_code6[c6])
        conn = sqlite3.connect("file:%s?mode=ro" % DB_PATH.as_posix(), uri=True)
        try:
            pri.update(ts for (ts,) in conn.execute("select ts_code from pool where status='active'") if ts in universe)
            pri.update(ts for (ts,) in conn.execute("select ts_code from holdings") if ts in universe)
        finally:
            conn.close()
        rest = [ts for ts in pool if ts not in pri]
        rest.sort(key=lambda ts: -(universe[ts].get("mcap") or 0))
        pool = [ts for ts in pool if ts in pri] + rest[:max(0, MAX_SCORE_POOL - len(pri))]
    return pool


def ensure_eltdx(cache: ed.EltCache, client: ed.EltClient, pe_codes: List[str], pool: List[str],
                 run_date: str, args, deadline: float, force_full: bool = False) -> Dict[str, Any]:
    """两轮：① 分支三全部票的 PE/PB（10Y）；② 评分池的分红+三报表+银行专项。

    - PE/PB：每天拉（接口无增量）；分红/财报/银行专项：7 天 TTL。
    - `--full`：忽略 fetch_log/TTL，全量重拉（首次播种手工跑）。
    - 到 `deadline` 立即停手，剩余用缓存；页面按每只票自己的数据日期标注。
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ok, fail, stopped = 0, 0, False

    def _stop() -> bool:
        nonlocal stopped
        if time.monotonic() > deadline:
            stopped = True
            return True
        return False

    def _fresh(code6: str, interface: str, days: int = 7) -> bool:
        last = cache.last_ok(code6, interface)
        if not last:
            return False
        try:
            return (datetime.now() - datetime.strptime(last[:10], "%Y-%m-%d")).days < days
        except ValueError:
            return False

    for idx, ts in enumerate(pe_codes, 1):
        if _stop():
            break
        code6 = ts.split(".")[0]
        if idx == 1 or idx % 20 == 0:
            log("  PE/PB %d/%d %s" % (idx, len(pe_codes), code6))
        for ind, key in (("0", "pepb_0"), ("1", "pepb_1")):
            if not force_full and cache.fetched_today(code6, key, run_date) and cache.get_pepb(code6, ind):
                continue
            try:
                if force_full:
                    merged = {}
                    for pg in (1, 2):
                        for r in client.pepb(ts, ind, page=pg):
                            merged[r[0]] = r
                    rows = [merged[k] for k in sorted(merged)]
                    if not rows:
                        raise RuntimeError("empty")
                    cache.put_pepb(code6, ind, rows, now, replace=True)
                else:
                    rows = client.pepb(ts, ind)  # 日常只拉 page2，旧历史保留
                    if not rows:
                        raise RuntimeError("empty")
                    cache.put_pepb(code6, ind, rows, now, replace=False)
                cache.log(code6, key, run_date, True)
                ok += 1
            except Exception as exc:  # noqa: BLE001
                cache.log(code6, key, run_date, False, "%s: %s" % (type(exc).__name__, exc))
                fail += 1

    for idx, ts in enumerate(pool, 1):
        if _stop():
            break
        code6 = ts.split(".")[0]
        if idx == 1 or idx % 10 == 0:
            log("  财报/分红 %d/%d %s" % (idx, len(pool), code6))
        if force_full or not _fresh(code6, "dividend", 7) or not cache.get_dividend(code6):
            try:
                rows = client.dividend(ts)
                cache.put_dividend(code6, rows, now)
                cache.log(code6, "dividend", run_date, True)
                ok += 1
            except Exception as exc:  # noqa: BLE001
                cache.log(code6, "dividend", run_date, False, "%s: %s" % (type(exc).__name__, exc))
                fail += 1
        nh = 0
        for rt in ("zcfzb", "lyb", "xjllb"):
            key = "fin_" + rt
            cached = cache.get_finance(code6, rt)
            if not force_full and _fresh(code6, key, 7) and cached:
                nh = cached[0][2]
                continue
            try:
                rows, nh = client.finance(ts, rt)
                cache.put_finance(code6, rt, rows, nh, now)
                cache.log(code6, key, run_date, True)
                ok += 1
            except Exception as exc:  # noqa: BLE001
                cache.log(code6, key, run_date, False, "%s: %s" % (type(exc).__name__, exc))
                fail += 1
        if nh == 1 and (force_full or not _fresh(code6, "bank", 7) or not cache.get_bank(code6)):
            try:
                metrics = client.bank_metrics(ts)
                if not metrics:
                    raise RuntimeError("empty")
                cache.put_bank(code6, metrics.get("rq") or run_date, metrics, now)
                cache.log(code6, "bank", run_date, True)
                ok += 1
            except Exception as exc:  # noqa: BLE001
                cache.log(code6, "bank", run_date, False, "%s: %s" % (type(exc).__name__, exc))
                fail += 1
    return {"ok": ok, "fail": fail, "stopped": stopped, "full": force_full}


def _cache_fresh(cache: ed.EltCache, code6: str, interface: str, days: int = 7) -> bool:
    last = cache.last_ok(code6, interface)
    if not last:
        return False
    try:
        return (datetime.now() - datetime.strptime(last[:10], "%Y-%m-%d")).days < days
    except ValueError:
        return False


def ensure_dividends(cache: ed.EltCache, client: ed.EltClient, ts_list: List[str],
                     run_date: str, args, deadline: float) -> Dict[str, Any]:
    """分支三底稿的 eltdx 分红 TTM 取数（只拉 dividend，7 天 TTL）。"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ok = fail = 0
    stopped = False
    total = len(ts_list)
    for idx, ts in enumerate(ts_list, 1):
        if time.monotonic() >= deadline:
            stopped = True
            break
        code6 = ts.split(".")[0]
        if idx == 1 or idx % 50 == 0:
            log("  分支三分红 %d/%d %s" % (idx, total, code6))
        if not args.full and _cache_fresh(cache, code6, "dividend", 7) and cache.get_dividend(code6):
            continue
        try:
            cache.put_dividend(code6, client.dividend(ts), now)
            cache.log(code6, "dividend", run_date, True)
            ok += 1
        except Exception as exc:  # noqa: BLE001
            cache.log(code6, "dividend", run_date, False, "%s: %s" % (type(exc).__name__, exc))
            fail += 1
    return {"ok": ok, "fail": fail, "stopped": stopped, "total": total}


def retry_failed(cache: ed.EltCache, client: ed.EltClient, universe: Dict[str, Dict[str, Any]],
                 run_date: str) -> Dict[str, Any]:
    """只补当天 fetch_log 里失败的接口（pepb 补 page1+page2，其余补对应接口）。"""
    ts_by_code6 = {q["code6"]: ts for ts, q in universe.items() if q.get("code6")}
    fails = cache.failed_today(run_date)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ok = fail = 0
    for code6, iface in fails:
        ts = ts_by_code6.get(code6)
        if not ts:
            continue
        try:
            if iface in ("pepb_0", "pepb_1"):
                ind = "0" if iface.endswith("0") else "1"
                merged = {}
                for pg in (1, 2):
                    for r in client.pepb(ts, ind, page=pg):
                        merged[r[0]] = r
                rows = [merged[k] for k in sorted(merged)]
                if not rows:
                    raise RuntimeError("empty")
                cache.put_pepb(code6, ind, rows, now, replace=True)
            elif iface == "dividend":
                cache.put_dividend(code6, client.dividend(ts), now)
            elif iface.startswith("fin_"):
                rt = iface[4:]
                rows, nh = client.finance(ts, rt)
                cache.put_finance(code6, rt, rows, nh, now)
            elif iface == "bank":
                metrics = client.bank_metrics(ts)
                if not metrics:
                    raise RuntimeError("empty")
                cache.put_bank(code6, metrics.get("rq") or run_date, metrics, now)
            else:
                continue
            cache.log(code6, iface, run_date, True)
            ok += 1
        except Exception as exc:  # noqa: BLE001
            cache.log(code6, iface, run_date, False, "%s: %s" % (type(exc).__name__, exc))
            fail += 1
    return {"ok": ok, "fail": fail, "total": len(fails)}


# ---------------------------------------------------------------- 个股指标

def _pepb_stats(cache: ed.EltCache, code6: str, pe_now: Optional[float] = None,
                pb_now: Optional[float] = None) -> Dict[str, Any]:
    """eltdx 10Y 序列：分位用最近 5Y 子集，最低 PB 用 10Y 全段。"""
    pe = cache.get_pepb(code6, "0")
    pb = cache.get_pepb(code6, "1")
    out = {"pe": None, "pb": None, "pe_pct": None, "pb_pct": None,
           "pe_n": 0, "pb_n": 0, "pe_as_of": None, "pb_as_of": None,
           "min_pb": None, "min_pb_date": None, "min_pb_price": None, "pb_ratio": None,
           "min_pb_window": "10Y"}
    if pe:
        last = pe[-1][0]
        cut = (datetime.strptime(last, "%Y-%m-%d") - timedelta(days=365 * 5)).strftime("%Y-%m-%d")
        win = [v for d, v, _ in pe if d >= cut]
        cur = pe_now if (pe_now is not None and pe_now > 0) else pe[-1][1]
        out.update(pe=cur, pe_as_of=last, pe_n=len(win),
                   pe_pct=sum(1 for v in win if v <= cur) / len(win) * 100 if len(win) >= 250 else None)
    if pb:
        last = pb[-1][0]
        cut = (datetime.strptime(last, "%Y-%m-%d") - timedelta(days=365 * 5)).strftime("%Y-%m-%d")
        win = [v for d, v, _ in pb if d >= cut]
        cur = pb_now if (pb_now is not None and pb_now > 0) else pb[-1][1]
        lo = min(pb, key=lambda x: x[1])  # 10Y 全段最低
        out.update(pb=cur, pb_as_of=last, pb_n=len(win), min_pb=lo[1], min_pb_date=lo[0], min_pb_price=lo[2])
        if lo[1]:
            out["pb_ratio"] = cur / lo[1]
        out["pb_pct"] = sum(1 for v in win if v <= cur) / len(win) * 100 if len(win) >= 250 else None
    return out


def _qfq_low(conn: sqlite3.Connection, ts_code: str, bars: int = 250) -> Optional[float]:
    rows = conn.execute(
        "select k.low, f.qfq_scale, f.qfq_offset from kline k "
        "left join factor f on f.ts_code=k.ts_code and f.trade_date=k.trade_date "
        "where k.ts_code=? order by k.trade_date desc limit ?", (ts_code, bars)).fetchall()
    vals = []
    for low, scale, off in rows:
        if low is None:
            continue
        vals.append(low * scale + (off or 0.0) if scale is not None else low)
    return min(vals) if vals else None


def _low_pct(conn: sqlite3.Connection, q: Dict[str, Any], quote_date8: str) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """(低点, 现价, 距低点%)：年内低点 = min(近1年 kline 前复权最低, 当日腾讯快照最低)。

    当日快照拿不到/停牌（quote_date8 不等于全市场交易日、或 low<=0）→ 返回 None，
    该票 lowpoint 标 missing，**不拿 T-1 低点冒充**。
    """
    low = _qfq_low(conn, q["ts_code"])
    price = q.get("price")
    today_low = q.get("low")
    if q.get("quote_date8") != quote_date8 or not price or price <= 0 or today_low is None or today_low <= 0 or low is None:
        return low, price, None
    low = min(low, today_low)
    return low, price, (price / low - 1.0) * 100.0


def _shares(local: Dict[str, Any], ts: str) -> Optional[float]:
    return local["shares"].get(ts)


def _ttm_dps(div_rows: List[Dict[str, Any]], quote_date: str) -> Tuple[float, bool]:
    """近 12 个月（按除权日）每股派息合计；无记录返回 (0, False)。"""
    cut = (datetime.strptime(quote_date, "%Y-%m-%d") - timedelta(days=365)).strftime("%Y-%m-%d")
    dps_ttm = 0.0
    has_ttm = False
    for r in div_rows:
        dps = ed.parse_dps(r.get("plan") or "")
        ex = r.get("ex_date")
        if dps and ex and cut <= ex <= quote_date:
            dps_ttm += dps
            has_ttm = True
    return dps_ttm, has_ttm


def _ttm_yield(div_rows: List[Dict[str, Any]], price: Optional[float], quote_date: str) -> Optional[float]:
    if not price or price <= 0:
        return None
    dps, has = _ttm_dps(div_rows, quote_date)
    return (dps / price * 100.0) if has else None


def _dividend_value(div_rows: List[Dict[str, Any]], price: Optional[float],
                    parent_ttm: Optional[float], shares: Optional[float], quote_date: str) -> Dict[str, Any]:
    """股息率TTM + 连续年数 + 分红率（TTM派息/每股收益TTM）→ 0-100。"""
    out = {"yield": None, "years": None, "payout": None, "dps_ttm": None, "value": None}
    if price is None or not price:
        return out
    dps_ttm, has_ttm = _ttm_dps(div_rows, quote_date)
    if not has_ttm:
        return out
    out["dps_ttm"] = round(dps_ttm, 4)
    out["yield"] = dps_ttm / price * 100.0
    years_set = set()
    for r in div_rows:
        y = int((r.get("rq") or "0")[:4]) if (r.get("rq") or "")[:4].isdigit() else 0
        if y and ed.parse_dps(r.get("plan") or ""):
            years_set.add(y)
    if years_set:
        y = max(years_set)
        n = 0
        while y in years_set:
            n += 1
            y -= 1
        out["years"] = n
    eps_ttm = (parent_ttm / shares) if (parent_ttm and shares) else None
    if eps_ttm and eps_ttm > 0:
        out["payout"] = dps_ttm / eps_ttm * 100.0
    # 组件分
    yield_s = min(100.0, out["yield"] / 5.0 * 100.0)
    years_s = min(100.0, (out["years"] or 0) / 10.0 * 100.0)
    payout_s = None
    p = out["payout"]
    if p is not None:
        if 30 <= p <= 70:
            payout_s = 100.0
        elif p < 30:
            payout_s = max(0.0, p / 30.0 * 100.0)
        else:
            payout_s = max(0.0, (100.0 - p) / 30.0 * 100.0)
    num, den = 0.5 * yield_s + 0.3 * years_s, 0.8
    if payout_s is not None:
        num += 0.2 * payout_s
        den = 1.0
    out["value"] = round(num / den, 2)
    return out


def _fin_rows(cache: ed.EltCache, code6: str, rt: str) -> Tuple[List[Tuple[str, Dict[str, Any]]], int]:
    rows = cache.get_finance(code6, rt)
    return [(rq, vals) for rq, vals, _ in rows], (rows[0][2] if rows else 0)


def _ttm_from(cache: ed.EltCache, code6: str, rt: str, key: str) -> Optional[float]:
    rows, _ = _fin_rows(cache, code6, rt)
    if not rows:
        return None
    return ed._ttm(ed._series(rows, key), rows[-1][0])


def _fh_bank(bank: Optional[Dict[str, Any]]) -> Optional[float]:
    if not bank:
        return None
    def band(v, full, zero, reverse=False):
        if v is None:
            return None
        if reverse:
            if v <= full:
                return 100.0
            if v >= zero:
                return 0.0
            return (zero - v) / (zero - full) * 100.0
        if v >= full:
            return 100.0
        if v <= zero:
            return 0.0
        return (v - zero) / (full - zero) * 100.0
    parts = [
        (band(bank.get("core_tier1"), 12.0, 6.0), 0.35),
        (band(bank.get("capital"), 16.0, 8.0), 0.20),
        (band(bank.get("npl"), 1.0, 3.0, reverse=True), 0.25),
        (band(bank.get("coverage"), 300.0, 100.0), 0.20),
    ]
    parts = [(s, w) for s, w in parts if s is not None]
    if not parts:
        return None
    return round(sum(s * w for s, w in parts) / sum(w for _, w in parts), 2)


def _fh_general(cache: ed.EltCache, code6: str) -> Tuple[Optional[float], Dict[str, Any]]:
    bal, _ = _fin_rows(cache, code6, "zcfzb")
    inc, _ = _fin_rows(cache, code6, "lyb")
    if not bal or not inc:
        return None, {}
    b = bal[-1][1]
    i = inc[-1][1]
    assets, liab = b.get("T039"), b.get("T062")
    short, long_, bonds = b.get("T040"), b.get("T054"), b.get("T055")
    profit, interest = i.get("T026"), i.get("T065")
    debt = (liab / assets * 100.0) if (assets and liab is not None) else None
    ib = ((short or 0) + (long_ or 0) + (bonds or 0)) / assets * 100.0 if assets else None
    cov = ((profit + interest) / interest) if (profit is not None and interest and interest > 0) else None

    def band(v, full, zero, reverse=False):
        if v is None:
            return None
        if reverse:
            if v <= full:
                return 100.0
            if v >= zero:
                return 0.0
            return (zero - v) / (zero - full) * 100.0
        if v >= full:
            return 100.0
        if v <= zero:
            return 0.0
        return (v - zero) / (full - zero) * 100.0

    parts = [
        (band(debt, 30.0, 100.0, reverse=True), 0.40),
        (band(ib, 5.0, 50.0, reverse=True), 0.35),
        (band(cov, 10.0, 0.0), 0.25),
    ]
    parts = [(s, w) for s, w in parts if s is not None]
    if not parts:
        return None, {"debt": debt, "ib": ib, "coverage": cov}
    return round(sum(s * w for s, w in parts) / sum(w for _, w in parts), 2), {
        "debt": None if debt is None else round(debt, 2),
        "ib": None if ib is None else round(ib, 2),
        "coverage": None if cov is None else round(cov, 2),
    }


def _mine_risk(cache: ed.EltCache, code6: str, name: str, nh: int) -> Tuple[Optional[float], Dict[str, Any]]:
    bal, _ = _fin_rows(cache, code6, "zcfzb")
    inc, _ = _fin_rows(cache, code6, "lyb")
    if not bal:
        return None, {}
    b = bal[-1][1]
    if nh == 1:
        goodwill, equity = b.get("T109"), b.get("T099")
        rece, inv = None, None
    else:
        goodwill, equity = b.get("T034"), b.get("T077")
        rece, inv = b.get("T010"), b.get("T016")
    gw = (goodwill / equity * 100.0) if (goodwill and equity) else None
    score = 100.0
    if gw is not None:
        if gw >= 50:
            score -= 25
        elif gw >= 30:
            score -= 15
        elif gw >= 10:
            score -= 5
    # 减值/扣非TTM（用归母净利TTM作分母，扣非不可得时）
    imp = None
    if inc:
        ttm_imp = ed._ttm(ed._series(inc, "T040"), inc[-1][0])
        parent_ttm = ed._ttm(ed._series(inc, "T051" if nh == 1 else "T030"), inc[-1][0])
        if ttm_imp is not None and parent_ttm and parent_ttm > 0:
            imp = ttm_imp / parent_ttm * 100.0
            if imp >= 50:
                score -= 15
            elif imp >= 20:
                score -= 8
    if is_st(name):
        score = 0.0
    return round(max(0.0, score), 2), {"goodwill": None if gw is None else round(gw, 2),
                                        "impairment": None if imp is None else round(imp, 2)}


def _roe_raw(cache: ed.EltCache, code6: str, nh: int) -> Dict[str, Any]:
    """扣非ROE(TTM)、近5年年报扣非ROE均值/标准差（东财三大报表口径）。"""
    lyb, _ = _fin_rows(cache, code6, "lyb")
    zcf, _ = _fin_rows(cache, code6, "zcfzb")
    if not lyb or not zcf:
        return {"ttm": None, "avg5": None, "std5": None}
    latest = lyb[-1][0]
    c010 = ed._ttm(ed._series(lyb, "cT010"), latest)
    eq = ed._series(zcf, "T099" if nh == 1 else "T077")
    if eq.get(latest) is None:
        eq = ed._series(zcf, "T077" if nh == 1 else "T099")
    eq_now = eq.get(latest)
    eq_prev = eq.get("%d-%s" % (int(latest[:4]) - 1, latest[5:]))
    roe_ttm = None
    if c010 is not None and eq_now and eq_prev:
        roe_ttm = c010 / ((eq_now + eq_prev) / 2.0) * 100.0
    roes = []
    for year in range(int(latest[:4]) - 1, int(latest[:4]) - 6, -1):
        fy = "%d-12-31" % year
        v = ed._latest(lyb, "cT010", fy)
        e = eq.get(fy)
        if v is not None and e:
            roes.append(v / e * 100.0)
    avg5 = sum(roes) / len(roes) if len(roes) == 5 else None
    std5 = statistics.pstdev(roes) if len(roes) == 5 else None
    return {"ttm": None if roe_ttm is None else round(roe_ttm, 2),
            "avg5": None if avg5 is None else round(avg5, 2),
            "std5": None if std5 is None else round(std5, 2)}


def _profit_raw(cache: ed.EltCache, code6: str, nh: int) -> Dict[str, Any]:
    """TTM扣非净利率、经营现金流/扣非TTM、单季扣非同比波动（20 个季度）。"""
    lyb, _ = _fin_rows(cache, code6, "lyb")
    xjl, _ = _fin_rows(cache, code6, "xjllb")
    if not lyb or not xjl:
        return {"margin": None, "cash": None, "cv": None}
    latest = lyb[-1][0]
    c010 = ed._ttm(ed._series(lyb, "cT010"), latest)
    rev_series = ed._series(lyb, "T008" if nh == 1 else "T035")
    if rev_series.get(latest) is None:
        rev_series = ed._series(lyb, "T008")
    rev = ed._ttm(rev_series, latest)
    ocf_series = ed._series(xjl, "T017")
    if ocf_series.get(latest) is None:
        ocf_series = ed._series(xjl, "T033")
    ocf = ed._ttm(ocf_series, latest)
    margin = c010 / rev * 100.0 if c010 is not None and rev else None
    cash = ocf / c010 if ocf is not None and c010 else None
    # 单季扣非同比：最近 20 个季度
    cum = ed._series(lyb, "cT010")
    rqs = [r[0] for r in lyb if r[0] <= latest][-20:]

    def single(rq: str) -> Optional[float]:
        y, md = rq[:4], rq[5:]
        if md == "03-31":
            return cum.get(rq)
        prev = {"06-30": "%s-03-31" % y, "09-30": "%s-06-30" % y, "12-31": "%s-09-30" % y}[md]
        a, b = cum.get(rq), cum.get(prev)
        return None if a is None or b is None else a - b

    yoy = []
    for rq in rqs:
        a, b = single(rq), single("%d-%s" % (int(rq[:4]) - 1, rq[5:]))
        if a is not None and b not in (None, 0):
            yoy.append(a / b - 1.0)
    cv = (statistics.pstdev(yoy) / abs(statistics.mean(yoy))
          if len(yoy) >= 2 and statistics.mean(yoy) else None)
    return {"margin": None if margin is None else round(margin, 2),
            "cash": None if cash is None else round(cash, 3),
            "cv": None if cv is None else round(cv, 2)}


def _stability_raw(cache: ed.EltCache, code6: str, nh: int) -> Dict[str, Any]:
    rows, _ = _fin_rows(cache, code6, "lyb")
    annual = [r for r in rows if r[0].endswith("-12-31")][-4:]
    key = "T008" if nh == 1 else "T035"
    vals = [r[1].get(key) for r in annual]
    if len(vals) < 4 or any(v is None or v <= 0 for v in vals):
        return {"cagr": None, "cv": None}
    g = [vals[i] / vals[i - 1] - 1.0 for i in range(1, 4)]
    prod = 1.0
    for x in g:
        prod *= 1 + x
    cagr = (prod ** (1 / 3) - 1) * 100.0
    mean = sum(g) / 3.0
    cv = (statistics.pstdev(g) / abs(mean)) if abs(mean) > 1e-9 else None
    return {"cagr": round(cagr, 2), "cv": None if cv is None else round(cv, 2)}


def _margin_raw(cache: ed.EltCache, code6: str, nh: int) -> Dict[str, Any]:
    """盈利边际变化原始值（eltdx 三大报表）：通用累计同比 vs 券商单季差分同比。"""
    lyb, _ = _fin_rows(cache, code6, "lyb")
    zcf, _ = _fin_rows(cache, code6, "zcfzb")
    xjl, _ = _fin_rows(cache, code6, "xjllb")
    out: Dict[str, Any] = {
        "kf_yoy": None, "rev_yoy": None, "ocf_yoy": None, "gmu_yoy": None,
        "roe_chg": None, "broker": (nh == 2), "base_neg": False,
        "narrowing": False, "turn_pos": False, "period": None,
    }
    if not lyb:
        return out
    rq = lyb[-1][0]
    rq_prev = "%d-%s" % (int(rq[:4]) - 1, rq[5:])
    out["period"] = rq
    lyb_m = {r[0]: r[1] for r in lyb}
    xjl_m = {r[0]: r[1] for r in xjl} if xjl else {}
    if rq_prev not in lyb_m:
        return out

    def _yoy(m: Dict[str, Dict[str, Any]], k: str) -> Optional[float]:
        a, b = m.get(rq, {}).get(k), m.get(rq_prev, {}).get(k)
        if a is None or b is None or b <= 0:
            return None
        return (a / b - 1.0) * 100.0

    def _sq_val(m: Dict[str, Dict[str, Any]], k: str, dt: str) -> Optional[float]:
        v = m.get(dt, {}).get(k)
        if v is None:
            return None
        md = dt[5:]
        if md == "03-31":
            return v
        prev_md = {"06-30": "03-31", "09-30": "06-30", "12-31": "09-30"}.get(md)
        if not prev_md:
            return None
        vp = m.get("%s-%s" % (dt[:4], prev_md), {}).get(k)
        return None if vp is None else (v - vp)

    def _sq_yoy(m: Dict[str, Dict[str, Any]], k: str) -> Optional[float]:
        a, b = _sq_val(m, k, rq), _sq_val(m, k, rq_prev)
        if a is None or b is None or b <= 0:
            return None
        return (a / b - 1.0) * 100.0

    rev_k = "T008" if (nh == 1 or lyb_m[rq].get("T035") is None) else "T035"
    gmu_k = "T051" if lyb_m[rq].get("T051") is not None else "T030"
    ocf_k = "T017" if xjl_m.get(rq, {}).get("T017") is not None else "T033"

    # ROE(TTM) 变动
    roe_now = roe_prev = None
    if zcf:
        eq_s = ed._series(zcf, "T099" if nh == 1 else "T077")
        if eq_s.get(rq) is None:
            eq_s = ed._series(zcf, "T077" if nh == 1 else "T099")
        c010_s = ed._series(lyb, "cT010")
        for tag_dt, assign in ((rq, "now"), (rq_prev, "prev")):
            v = ed._ttm(c010_s, tag_dt)
            e1 = eq_s.get(tag_dt)
            e0 = eq_s.get("%d-%s" % (int(tag_dt[:4]) - 1, tag_dt[5:]))
            if v is not None and e1 and e0 and (e1 + e0) != 0:
                val = v / ((e1 + e0) / 2.0) * 100.0
                if assign == "now":
                    roe_now = val
                else:
                    roe_prev = val

    if nh == 2:
        kf_yoy = _sq_yoy(lyb_m, "cT010")
        gmu_yoy = _sq_yoy(lyb_m, gmu_k)
        rev_yoy = _sq_yoy(lyb_m, rev_k)
        if kf_yoy is None:
            kf_yoy = _yoy(lyb_m, "cT010")
        if rev_yoy is None:
            rev_yoy = _yoy(lyb_m, rev_k)
        roe_chg = ((roe_now / roe_prev - 1.0) * 100.0
                   if (roe_now is not None and roe_prev is not None and roe_prev > 0) else None)
        out.update({
            "kf_yoy": None if kf_yoy is None else round(kf_yoy, 2),
            "gmu_yoy": None if gmu_yoy is None else round(gmu_yoy, 2),
            "rev_yoy": None if rev_yoy is None else round(rev_yoy, 2),
            "roe_chg": None if roe_chg is None else round(roe_chg, 2),
        })
        return out

    kf_k = "cT010" if lyb_m[rq].get("cT010") is not None else gmu_k
    kf_now, kf_prev = lyb_m[rq].get(kf_k), lyb_m[rq_prev].get(kf_k)
    base_neg = bool(kf_prev is not None and kf_prev <= 0)
    turn_pos = bool(base_neg and kf_now is not None and kf_now > 0)
    narrowing = bool(base_neg and not turn_pos and kf_now is not None and kf_prev is not None and kf_now > kf_prev)
    kf_yoy = None if base_neg else _yoy(lyb_m, kf_k)
    rev_yoy = _yoy(lyb_m, rev_k)
    ocf_yoy = _yoy(xjl_m, ocf_k) if rq_prev in xjl_m else None
    roe_chg = (roe_now - roe_prev) if (roe_now is not None and roe_prev is not None) else None
    out.update({
        "kf_yoy": None if kf_yoy is None else round(kf_yoy, 2),
        "rev_yoy": None if rev_yoy is None else round(rev_yoy, 2),
        "ocf_yoy": None if ocf_yoy is None else round(ocf_yoy, 2),
        "roe_chg": None if roe_chg is None else round(roe_chg, 2),
        "base_neg": base_neg,
        "narrowing": narrowing,
        "turn_pos": turn_pos,
    })
    return out


# ---------------------------------------------------------------- 分支三/四

def prefilter_base(universe: Dict[str, Dict[str, Any]], local: Dict[str, Any], quote_date8: str) -> List[str]:
    """硬规则前置：ST / PE / 市值 / 上市年限；股息率留到 eltdx TTM 取数后再筛。"""
    out = []
    skipped = {"st": 0, "pe": 0, "mcap": 0, "age": 0}
    for ts, q in universe.items():
        if not (q.get("kind") or "").startswith("GP-A"):
            continue
        if is_st(q["name"]):
            skipped["st"] += 1
            continue
        pe = q.get("pe_dyn") if q.get("pe_dyn") is not None else q.get("pe")
        if pe is None or not (0 < pe <= 25):
            skipped["pe"] += 1
            continue
        mcap = q.get("mcap")
        if mcap is None or mcap < 200:
            skipped["mcap"] += 1
            continue
        first = local["first_date"].get(ts)
        if first and days_between(first, quote_date8) < 365:
            skipped["age"] += 1
            continue
        out.append(ts)
    out.sort()
    log("分支三底稿：%d 只（剔除 ST %d / PE %d / 市值 %d / 上市不足1年 %d）"
        % (len(out), skipped["st"], skipped["pe"], skipped["mcap"], skipped["age"]))
    return out


def dividend_filter(base: List[str], universe: Dict[str, Dict[str, Any]],
                    cache: ed.EltCache, quote_iso: str) -> Tuple[List[str], Dict[str, float], int, int]:
    """eltdx TTM 派息 / 当前股价；无记录/预案无金额 → missing 并排除。"""
    out = []
    div_map: Dict[str, float] = {}
    missing = low = 0
    for ts in base:
        q = universe[ts]
        y = _ttm_yield(cache.get_dividend(q["code6"]), q.get("price"), quote_iso)
        if y is None:
            missing += 1
            continue
        if y < 3.0:
            low += 1
            continue
        div_map[ts] = round(y, 4)
        out.append(ts)
    log("分支三股息率过滤：≥3%% %d 只（missing %d / 低于3%% %d）" % (len(out), missing, low))
    return out, div_map, missing, low


def build_branch3(candidates: List[str], universe: Dict[str, Dict[str, Any]], local: Dict[str, Any],
                  cache: ed.EltCache, conn: sqlite3.Connection, quote_date8: str, args,
                  div_map: Dict[str, float], quote_iso: str) -> Dict[str, Any]:
    rows = []
    for ts in candidates:
        q = universe[ts]
        code6 = q["code6"]
        pe_ttm = q.get("pe") if q.get("pe") is not None else q.get("pe_dyn")
        st = _pepb_stats(cache, code6, pe_ttm, q.get("pb"))
        low, price, low_pct = _low_pct(conn, q, quote_date8)
        temp = calc.temp_of(st["pe_pct"], float(args.emo), float(args.cap))
        zone, act = calc.zone_of(temp)
        baby = None
        if low_pct is not None:
            baby = "贴合婴儿底" if low_pct <= 10 else ("已脱离底部" if low_pct <= 25 else "已反弹")
        rows.append({
            "code": code6, "ts_code": ts, "name": q["name"], "market": market_of(code6),
            "quote_time": q.get("quote_time"), "price": q.get("price"), "chg": q.get("chg"),
            "pe": q.get("pe_dyn") if q.get("pe_dyn") is not None else q.get("pe"), "pb": q.get("pb"),
            "min_pb": None if st["min_pb"] is None else round(st["min_pb"], 4),
            "min_pb_date": st["min_pb_date"],
            "min_pb_price": None if st["min_pb_price"] is None else round(st["min_pb_price"], 2),
            "pb_ratio": None if st["pb_ratio"] is None else round(st["pb_ratio"], 2),
            "min_pb_window": "10Y",
            "div": None if div_map.get(ts) is None else round(div_map[ts], 2),
            "div_as_of": quote_date8, "div_stale": False,
            "pe_pct": None if st["pe_pct"] is None else round(st["pe_pct"], 2),
            "pe_n": st["pe_n"], "pe_window": st["pe_as_of"],
            "value_as_of": st["pe_as_of"],
            "dist_low": None if low_pct is None else round(low_pct, 2),
            "temp": temp, "zone": zone, "act": act, "baby": baby, "mcap": q.get("mcap"),
        })
    return {
        "as_of": universe[candidates[0]]["quote_time"] if candidates else None,
        "quote_date": quote_date8, "div_as_of": quote_date8, "div_stale": False,
        "value_window": "5Y 分位（eltdx 10Y 序列子集）",
        "min_pb_window": "10Y",
        "value_as_of": max((r["value_as_of"] or "" for r in rows), default=None) or None,
        "value_errors": 0,
        "count": len(rows),
        "filters": {"mcap_min": 200, "pe_max": 25, "div_min": 3, "list_years_min": 1},
        "slider_default": {"emo": args.emo, "cap": args.cap},
        "rows": rows,
    }


def build_branch4(pool: List[str], universe: Dict[str, Dict[str, Any]], local: Dict[str, Any],
                  cache: ed.EltCache, conn: sqlite3.Connection, quote_date8: str, quote_iso: str) -> Dict[str, Any]:
    rows = []
    for ts in pool:
        q = universe[ts]
        code6 = q["code6"]
        pe_ttm = q.get("pe") if q.get("pe") is not None else q.get("pe_dyn")
        st = _pepb_stats(cache, code6, pe_ttm, q.get("pb"))
        val = calc.valuation_score(st["pe_pct"], st["pb_pct"])
        low, price, low_pct = _low_pct(conn, q, quote_date8)
        lowpoint = calc.lowpoint_score(low_pct)
        # 分红
        parent_ttm = _ttm_from(cache, code6, "lyb", "T051" if _fin_rows(cache, code6, "zcfzb")[1] == 1 else "T030")
        div = _dividend_value(cache.get_dividend(code6), price, parent_ttm, _shares(local, ts), quote_iso)
        # 财务健康
        nh = _fin_rows(cache, code6, "zcfzb")[1]
        if nh == 1:
            bank = cache.get_bank(code6)
            fh, fh_raw = _fh_bank(bank), {"bank": bank}
        elif nh == 0:
            fh, fh_raw = _fh_general(cache, code6)
        else:
            fh, fh_raw = None, {}
        mine, mine_raw = _mine_risk(cache, code6, q["name"], nh)
        stab = _stability_raw(cache, code6, nh)
        roe_raw = _roe_raw(cache, code6, nh)
        roe_val = calc.roe_score(roe_raw["ttm"], roe_raw["avg5"], roe_raw["std5"], bank=(nh == 1))
        profit_raw = _profit_raw(cache, code6, nh)
        profit_val = calc.profit_score(profit_raw["margin"], profit_raw["cash"], profit_raw["cv"], bank=(nh == 1))
        margin_raw = _margin_raw(cache, code6, nh)
        margin_val = calc.margin_score(
            margin_raw["kf_yoy"], margin_raw["rev_yoy"], margin_raw["ocf_yoy"], margin_raw["roe_chg"],
            broker=bool(margin_raw["broker"]), gmu_yoy=margin_raw["gmu_yoy"],
            base_neg=bool(margin_raw["base_neg"]), narrowing=bool(margin_raw["narrowing"]),
            turn_pos=bool(margin_raw["turn_pos"]),
        )

        dims: Dict[str, Optional[float]] = {k: None for k in calc.SCORE_WEIGHTS}
        dims.update({"valuation": val, "dividend": div["value"], "financial_health": fh,
                     "mine_risk": mine, "lowpoint": lowpoint, "roe": roe_val, "profit": profit_val,
                     "margin": margin_val,
                     "stability": calc.stability_score(stab["cagr"], stab["cv"])})
        avail_w = sum(calc.SCORE_WEIGHTS[k] for k, v in dims.items() if v is not None)
        partial = avail_w < 0.90
        total = calc.weighted_total(dims) if avail_w >= 0.30 else None
        grade, action = (None, None) if partial else calc.grade_of(total)
        stars = None if partial else calc.stars_of(total)
        rows.append({
            "code": code6, "ts_code": ts, "name": q["name"],
            "score": total, "grade": grade, "action": action, "stars": stars,
            "partial": partial, "dims": dims, "pct_from_low": low_pct,
            "note": ("缺维，不出评级/五星/动作（分数仅作对账）" if partial and total is not None
                     else ("有效权重不足 0.30，不出总分" if total is None else None)),
            "raw": {
                "pe": st["pe"], "pb": st["pb"], "div": div["yield"],
                "roe": roe_raw["ttm"],
                "roe_avg5": roe_raw["avg5"], "roe_std5": roe_raw["std5"],
                "net_margin": profit_raw["margin"], "cash": profit_raw["cash"], "q_cv": profit_raw["cv"],
                "margin_detail": margin_raw,
                "mcap": q.get("mcap"),
                "report_date": max((r[0] for r in _fin_rows(cache, code6, "lyb")[0]), default=None),
                "pe_pct": None if st["pe_pct"] is None else round(st["pe_pct"], 2),
                "pb_pct": None if st["pb_pct"] is None else round(st["pb_pct"], 2),
                "pe_n": st["pe_n"], "pb_n": st["pb_n"],
                "min_pb_window": "10Y",
                "year_low": None if low is None else round(low, 2),
                "price": None if price is None else round(price, 2),
                "dps_ttm": div["dps_ttm"], "years": div["years"],
                "payout": None if div["payout"] is None else round(div["payout"], 2),
                "cagr": stab["cagr"], "cv": stab["cv"],
                "fh": fh_raw, "mine": mine_raw,
            },
        })
    rows.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), r["code"]))
    periods: Dict[str, int] = {}
    for r in rows:
        rd = r["raw"].get("report_date")
        if rd:
            periods[rd] = periods.get(rd, 0) + 1
    report_mode = max(periods, key=periods.get) if periods else None
    report_max = max(periods) if periods else None
    return {
        "as_of": quote_date8, "version": "v2.0",
        "weights": calc.SCORE_WEIGHTS, "weights_sum": calc.SCORE_WEIGHTS_SUM,
        "dims": [{"key": k, "label": label, "weight": w} for k, label, w in calc.SCORE_DIMS],
        "missing_dims": [],
        "missing_reasons": {},
        "missing_note": None,
        "weights_note": "v2.0 九维权重合计 %s（原样，不归一成 100%%）；总分 = Σ(value×weight)/Σweight。" % calc.SCORE_WEIGHTS_SUM,
        "mapping_note": "valuation：腾讯动态 PE/腾讯 PB 作当前值 + eltdx 5Y 分位；lowpoint：kline+factor 前复权 250 日最低；dividend：TTM 派息/现价 + 连续年数 + TTM派息/每股收益；financial_health：银行四项/一般三项；mine_risk：商誉/减值/ST 扣分制；roe/profit/margin：全部由 eltdx 三大报表（lyb/xjllb/zcfzb）直接计算，其中盈利边际变化按通用累计同比（35%扣非+30%营收+20%现金流+15%ROE变动）与券商单季差分同比（30%单季扣非+25%单季归母+25%单季营收+20%ROE同比）双口径实现；stability：原站 123 样本反解分段线性（max 残差 0.34）。",
        "version_note": "原站页面文案仍写 v1.1，服务端 /api/score 返回 score_version=v2.0；本卡已实现 v2.0 全部九维。",
        "bank_note": "原站 600036「核心一级资本 16.89%」实为一级资本充足率；本站按通达信银行专项真值 14.39% 计算（拨备覆盖 391.73%，研报口径 389.39% 仅并列备注）。",
        "pool_note": "评分池 = 分支三候选 + 自选池/持仓 + 10 只基准样本，共 %d 只；不是全市场。" % len(rows),
        "report_latest": report_mode, "report_max": report_max,
        "partial": False,
        "available_dims": [k for k, _, _ in calc.SCORE_DIMS],
        "available_weight": calc.SCORE_WEIGHTS_SUM,
        "count": len(rows), "rows": rows,
    }


# ---------------------------------------------------------------- 主流程

def main(argv: Optional[Sequence[str]] = None) -> int:
    global OUT_DIR
    ap = argparse.ArgumentParser(description="大霄观测产物生成")
    ap.add_argument("--data-dir", default=None, help="数据目录（独立部署时覆盖 DB_PATH 与默认 OUT_DIR）")
    ap.add_argument("--panel-dir", default=None, help="兼容 daily_update 传参（忽略，产物固定落 OUT_DIR）")
    ap.add_argument("--out", default=None, help="产物目录（默认 <data-dir>/panel_v2/daxiao）")
    ap.add_argument("--date", default=None, help="交易日 YYYYMMDD（链里传入；缺省今天）")
    ap.add_argument("--limit", type=int, default=0, help="分支三只处理前 N 只（调试）")
    ap.add_argument("--fast", action="store_true", help="独立便携快速模式：实时生成指数估值(B1/B2)+宏观指标，跳过重度全市场 F10 抓取")
    ap.add_argument("--skip-eltdx", action="store_true", help="跳过 eltdx 取数（只用缓存，调试）")
    ap.add_argument("--full", action="store_true", help="首次全量：忽略当天/7天缓存全部重拉（手工执行，别挂链）")
    ap.add_argument("--retry-failed", action="store_true", help="只补当天 fetch_log 失败的接口，然后重算产物")
    ap.add_argument("--interval", type=float, default=DEFAULT_INTERVAL, help="eltdx 请求间隔秒（默认 0.5）")
    ap.add_argument("--emo", type=float, default=75.0, help="分支三情绪温度默认值")
    ap.add_argument("--cap", type=float, default=10.0, help="分支三资金温度默认值")
    ap.add_argument("--keep", type=int, default=20, help="日期化产物保留份数")
    ap.add_argument("--no-cache", action="store_true", help="忽略东财/中证当日 HTTP 缓存")
    ap.add_argument("--index-only", action="store_true", help="只重算 branch1/branch2 并合并进现有产物（晚间补刷）")
    args = ap.parse_args(argv)

    global DISABLE_HTTP_CACHE, DB_PATH, OUT_DIR, HTTP_CACHE_DIR
    DISABLE_HTTP_CACHE = bool(args.no_cache)
    if args.data_dir:
        dd = Path(args.data_dir).expanduser().resolve()
        DB_PATH = dd / "track_pool.db"
        if not args.out:
            OUT_DIR = dd / "panel_v2" / "daxiao"
    if args.out:
        OUT_DIR = Path(args.out).expanduser().resolve()
    HTTP_CACHE_DIR = OUT_DIR / "cache" / "http"
    (OUT_DIR / "hist").mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "cache").mkdir(parents=True, exist_ok=True)

    run_date8 = args.date or datetime.now().strftime("%Y%m%d")
    t0 = time.perf_counter()
    t0_mono = time.monotonic()

    log("1/7 沪深300日线（eltdx 主源 / 东财兜底）")
    bars = fetch_hs300()
    log("     %s → %s，%d 根（%s）" % (bars["dates"][0], bars["dates"][-1], len(bars["dates"]), bars.get("source") or "eltdx"))

    log("2/7 指数 PE/点位（%d 只：中证 + 深市/蛋卷）" % len(INDEX_DEFS))
    target_iso = "%s-%s-%s" % (run_date8[:4], run_date8[4:6], run_date8[6:8])
    target_trade = target_iso in bars["dates"]
    attempts = (2 if args.index_only else 1) if target_trade else 1
    csi = fetch_all_indices(target_iso=target_iso, target_trade=target_trade,
                            attempts=attempts, no_cache=bool(args.no_cache))
    if "000300" not in csi:
        log("中证 000300 不可用：终止")
        return 2

    b1 = build_branch1(bars, csi["000300"])
    b2 = build_branch2(csi, (csi["000300"]["pe"][-1][0] if csi["000300"].get("pe") else csi["000300"]["dates"][-1]), target_iso)
    macro_doc = jzz_macro.fetch_macro(OUT_DIR / "cache", force=bool(args.no_cache))
    log("     宏观经济 %d 项指标，最新期 %s" % (macro_doc.get("count", 0), macro_doc.get("as_of")))

    if args.fast:
        latest = OUT_DIR / "daxiao_latest.json"
        prev_b3: Dict[str, Any] = {"as_of": target_iso, "count": 0, "rows": [],
                                   "note": "快速模式（已加载沪深300+14宽基指数+宏观20项；如需全市场蓝筹 F10 财报池请跑 --full）"}
        prev_b4: Dict[str, Any] = {"as_of": target_iso, "count": 0, "rows": []}
        if latest.is_file():
            try:
                old = json.loads(latest.read_text(encoding="utf-8"))
                if isinstance(old.get("branch3"), dict) and old["branch3"].get("rows"):
                    prev_b3 = old["branch3"]
                if isinstance(old.get("branch4"), dict) and old["branch4"].get("rows"):
                    prev_b4 = old["branch4"]
            except Exception:  # noqa: BLE001
                pass
        artifact = {
            "schema": 1, "plugin": "daxiao",
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "run_date": run_date8,
            "duration_s": round(time.perf_counter() - t0, 1),
            "fetch": {"ok": len(csi), "fail": 0, "stopped": False, "full": False, "fast": True},
            "sources": {
                "branch1_price": "东财 push2his 沪深300 日线（http）",
                "branch1_pe": "中证 index-perf（peg 字段，2012 起）",
                "branch2_pe": "中证 index-perf + 蛋卷深市指数 PE",
                "macro": "国家统计局 (data.stats.gov.cn) 20 项核心指标",
            },
            "branch1": b1, "branch2": b2, "branch3": prev_b3, "branch4": prev_b4, "macro": macro_doc,
        }
        write_outputs(artifact, run_date8, args.keep)
        return 0

    if args.index_only:
        latest = OUT_DIR / "daxiao_latest.json"
        if not latest.is_file():
            log("--index-only：没有现成产物，先跑全量")
            return 3
        doc = json.loads(latest.read_text(encoding="utf-8"))
        doc["generated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        doc["run_date"] = run_date8
        doc["duration_s"] = round(time.perf_counter() - t0, 1)
        doc["branch1"] = b1
        doc["branch2"] = b2
        doc["macro"] = macro_doc
        write_outputs(doc, run_date8, args.keep)
        return 0

    log("3/7 腾讯全市场行情")
    conn = sqlite3.connect("file:%s?mode=ro" % DB_PATH.as_posix(), uri=True)
    try:
        latest = conn.execute("select max(trade_date) from kline").fetchone()[0]
        all_codes = [r[0] for r in conn.execute("select ts_code from kline where trade_date=?", (latest,))]
    finally:
        conn.close()
    universe = fetch_tencent(all_codes)
    log("     行情 %d/%d 只，交易日 %s" % (len(universe), len(all_codes), latest))
    if not universe:
        log("腾讯行情全失败：终止")
        return 3
    quote_date8 = max((q.get("quote_date8") or "") for q in universe.values())
    quote_iso = "%s-%s-%s" % (quote_date8[:4], quote_date8[4:6], quote_date8[6:8])

    log("4/7 本地库")
    local = load_local_db()
    log("     本地库财报 %d 只（股息率已改 eltdx TTM）" % len(local["fund_latest"]))

    log("5/7 计算分支一/二/三候选")
    log("     分支一 %s 温度 %s" % (b1["as_of"], b1["temp"]))
    log("     分支二 %s 温度 %s" % (b2["as_of"], b2["rows"][0]["temp"] if b2["rows"] else None))
    base = prefilter_base(universe, local, quote_date8)
    cache = ed.EltCache(OUT_DIR / "cache" / "eltdx.sqlite")
    client = ed.EltClient(interval=args.interval, timeout=3.0)
    conn2 = sqlite3.connect("file:%s?mode=ro" % DB_PATH.as_posix(), uri=True)
    try:
        log("6/7 eltdx 取数（分支三股息率 → PE/PB 5Y、分红、三大报表、银行专项）")
        budget = 3600.0 if args.full else ELT_BUDGET_S
        deadline = t0_mono + budget
        div_deadline = deadline
        if args.skip_eltdx or args.retry_failed:
            div_fetch = {"ok": 0, "fail": 0, "stopped": False, "total": len(base)}
        else:
            if not args.full and cache.count_pepb_codes() < 20:
                log("缓存未播种（pepb codes < 20）：先手工跑 --full，链上只做增量")
                return 4
            div_fetch = ensure_dividends(cache, client, base, run_date8, args, div_deadline)
            log("     分支三分红取数：成功 %d / 失败 %d / 预算用尽 %s"
                % (div_fetch["ok"], div_fetch["fail"], "是" if div_fetch["stopped"] else "否"))

        candidates, div_map, div_missing, div_low = dividend_filter(base, universe, cache, quote_iso)
        todo = candidates[: args.limit] if args.limit else candidates
        pool = _pool_codes(universe, local, [{"ts_code": ts} for ts in todo])
        log("分支四评分池：%d 只（F10 重的部分上限 %d）" % (len(pool), MAX_SCORE_POOL))

        if args.skip_eltdx:
            log("     跳过取数（--skip-eltdx）")
            fetch_info = {"ok": 0, "fail": 0, "stopped": False, "full": False}
        elif args.retry_failed:
            retry_info = retry_failed(cache, client, universe, run_date8)
            log("     补拉失败 %d 条：成功 %d / 剩余 %d" % (retry_info["total"], retry_info["ok"], retry_info["fail"]))
            fetch_info = {"ok": retry_info["ok"], "fail": retry_info["fail"],
                          "stopped": False, "full": False}
        else:
            pe_codes = list(dict.fromkeys(list(todo) + list(pool)))
            fetch_info = ensure_eltdx(cache, client, pe_codes, pool, run_date8, args, deadline,
                                      force_full=bool(args.full))
            fetch_info["ok"] += div_fetch["ok"]
            fetch_info["fail"] += div_fetch["fail"]
            fetch_info["stopped"] = bool(fetch_info.get("stopped") or div_fetch.get("stopped"))
        log("     eltdx 请求成功 %d / 失败 %d / 预算用尽 %s"
            % (fetch_info["ok"], fetch_info["fail"], "是" if fetch_info.get("stopped") else "否"))
        _tot = fetch_info["ok"] + fetch_info["fail"]
        fetch_info["fail_rate"] = round(fetch_info["fail"] / _tot, 4) if _tot else 0.0
        if _tot and fetch_info["fail_rate"] > 0.02:
            log("     失败率 %.2f%% > 2%%，需检查请求节奏/重试策略" % (fetch_info["fail_rate"] * 100))
        b3 = build_branch3(todo, universe, local, cache, conn2, quote_date8, args, div_map, quote_iso)
        log("     分支三 %d 行" % b3["count"])
        b4 = build_branch4(pool, universe, local, cache, conn2, quote_date8, quote_iso)
        log("     分支四 %d 只（有分 %d）" % (b4["count"], sum(1 for r in b4["rows"] if r["score"] is not None)))
    finally:
        cache.close()
        conn2.close()

    b2_as_of = csi["000300"]["dates"][-1]
    artifact = {
        "schema": 1, "plugin": "daxiao",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "run_date": run_date8,
        "duration_s": round(time.perf_counter() - t0, 1),
        "fetch": {"ok": fetch_info["ok"], "fail": fetch_info["fail"],
                  "stopped": bool(fetch_info.get("stopped")), "full": bool(fetch_info.get("full")),
                  "budget_s": ELT_BUDGET_S},
        "sources": {
            "branch1_price": "东财 push2his 沪深300 日线（http）",
            "branch1_pe": "中证 index-perf（peg 字段，2012 起）",
            "branch2_pe": "中证 index-perf（peg 字段，2012 起）",
            "branch3_quote": "腾讯 qt.gtimg.cn",
            "branch3_value": "eltdx stock_pepb_percentile（5Y）",
        "branch3_div": "eltdx dividend_financing（TTM 派息 / 现价，div_as_of=行情日）",
            "branch4_value": "eltdx stock_pepb_percentile / finance_report / dividend_financing / 7709 文本 F10",
            "local_db": "data/track_pool.db（股本 / kline+factor / 财报）",
            "macro": "国家统计局 (data.stats.gov.cn) 20 项核心指标",
        },
        "branch1": b1, "branch2": b2, "branch3": b3, "branch4": b4, "macro": macro_doc,
    }
    write_outputs(artifact, run_date8, args.keep)
    tot = fetch_info["ok"] + fetch_info["fail"]
    if fetch_info.get("stopped"):
        log("eltdx 预算用尽：产物已写，但部分票未拉到当日数据（页面按每只票数据日期标注）")
        return 4
    if tot and fetch_info["fail"] > max(5, tot * 0.05):
        log("eltdx 失败率过高（%d/%d）：产物已写，链上告警" % (fetch_info["fail"], tot))
        return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
