# -*- coding: utf-8 -*-
r"""dragon_penetration_build.py · 多指数龙队穿透率离线回补 / 日更 / 持仓审计工具

【职责与数据源红线】
  - 读取 projects/panel-v2/config/dragon_etf_registry.json（配置与代码彻底解耦）
  - 沪市 ETF 份额：上交所官方 COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L（TOT_VOL 单位=万份，÷1e4→亿份）
  - 深市 ETF 份额：深交所官方历史报表 CATALOGID=scsj_fund_jjgm（全3年精确日频直出，带明确日期列）+ CATALOGID=1945 兜底
  - ETF 与指数日线：eltdx 直连不复权收盘价（严禁 qfq，严禁停更 vipdoc / track_pool.db）
  - 全A 分母：东财 RPTA_RZRQ_LSHJ::LTSZ × 0.495（T日未披露时用 sh880008 日涨幅外推）
  - 创业板指（399006.SZ，创业板100，15只纯跟踪ETF）：深交所 scsj_fund_jjgm 官档全历史日频直出（升级A级）；若未来存在无日频的C级指数则仍严格仅输出季报锚点绝不伪造
  - 严禁触碰：TQ 17709 / QMT 58610 / 腾讯 vals[72] / 000985

【用法】
  python -X utf8 projects\panel-v2\tools\dragon_penetration_build.py --backfill
  python -X utf8 projects\panel-v2\tools\dragon_penetration_build.py --update-today [--date YYYY-MM-DD]
  python -X utf8 projects\panel-v2\tools\dragon_penetration_build.py --audit-holdings
"""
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

WS: Path = PANEL_V2
DATA_DIR: Path = PANEL_V2 / "data"
OUT_DIR: Path = DATA_DIR / "panel_v2" / "intraday"
OUT_PATH: Path = OUT_DIR / "dragon_penetration_latest.json"
CACHE_DIR: Path = OUT_DIR / "penetration_cache"
CACHE_SSE_DIR: Path = CACHE_DIR / "sse"
CACHE_SZSE_DIR: Path = CACHE_DIR / "szse"
CACHE_PRICES_PATH: Path = CACHE_DIR / "prices_eltdx.json"
CACHE_LTSZ_PATH: Path = CACHE_DIR / "em_rzrq_ltsz.json"
CACHE_GMBD_PATH: Path = CACHE_DIR / "em_gmbd.json"
CACHE_L2_PATH: Path = CACHE_DIR / "cah_l2_159915.json"

PHASE1_SSE_CACHE: Path = WS / "OH-Works" / "临时文件" / "_inbox" / "20261215_hs300_penetration" / "model" / "cache_sse"
SZSE_ARCHIVE_DIR: Path = DATA_DIR / "panel" / "etf_share_szse"
ETF_SNAPSHOT_PATH: Path = DATA_DIR / "panel" / "etf_snapshot_latest.json"


def _default_ws_root() -> Path:
    env_ws = os.environ.get("PANEL_V2_WS", "").strip()
    if env_ws:
        return Path(env_ws).expanduser().resolve()
    parents = _SCRIPT_PATH.parents
    if len(parents) >= 4 and parents[2].name == "projects":
        return parents[3]
    return PANEL_V2


def configure_paths(
    ws_dir: Optional[str | Path] = None,
    data_dir: Optional[str | Path] = None,
    out_dir: Optional[str | Path] = None,
) -> None:
    """按 命令行 > 环境变量 > 自动推导（OH-WorkSpace 或独立仓库根）配置全部路径。"""
    global WS, DATA_DIR, OUT_DIR, OUT_PATH, CACHE_DIR, CACHE_SSE_DIR, CACHE_SZSE_DIR
    global CACHE_PRICES_PATH, CACHE_LTSZ_PATH, CACHE_GMBD_PATH, CACHE_L2_PATH
    global PHASE1_SSE_CACHE, SZSE_ARCHIVE_DIR, ETF_SNAPSHOT_PATH

    WS = Path(ws_dir).expanduser().resolve() if ws_dir else _default_ws_root()

    if data_dir:
        DATA_DIR = Path(data_dir).expanduser().resolve()
    elif os.environ.get("PANEL_V2_DATA_DIR", "").strip():
        DATA_DIR = Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve()
    else:
        DATA_DIR = WS / "data"

    if out_dir:
        OUT_DIR = Path(out_dir).expanduser().resolve()
    elif data_dir:
        OUT_DIR = DATA_DIR / "panel_v2" / "intraday"
    elif os.environ.get("PANEL_V2_OUT_DIR", "").strip():
        env_out = Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve()
        OUT_DIR = env_out if env_out.name == "intraday" else (env_out / "intraday")
    else:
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


configure_paths()

SSE_URL = (
    "https://query.sse.com.cn/commonQuery.do"
    "?sqlId=COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L"
    "&STAT_DATE=%s&pageHelp.pageSize=2000&pageHelp.pageNo=1"
    "&pageHelp.beginPage=1&pageHelp.endPage=1"
)
SSE_HDR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://www.sse.com.cn/",
}
SSE_ANCHORS = ("510300", "510050")
SZSE_META_URL = (
    "https://www.szse.cn/api/report/ShowReport/data"
    "?SHOWTYPE=JSON&CATALOGID=1945&TABKEY=tab1&PAGENO=1"
)
SZSE_XLSX_URL = (
    "https://www.szse.cn/api/report/ShowReport"
    "?SHOWTYPE=xlsx&CATALOGID=1945&TABKEY=tab1"
)
SZSE_HIST_XLSX_URL = (
    "https://www.szse.cn/api/report/ShowReport"
    "?SHOWTYPE=xlsx&CATALOGID=scsj_fund_jjgm&TABKEY=tab1"
    "&txtStart=%s&txtEnd=%s&jjlb=ETF"
)
SZSE_HDR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://www.szse.cn/market/product/list/etfList/index.html",
}
SZSE_MIN_COUNT = 500
SZSE_HIST_MIN_COUNT = 100
_DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EM_HDR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://fundf10.eastmoney.com/",
}
EM_DATA_HDR = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://data.eastmoney.com/rzrq/",
}

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE
_NO_PROXY_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPSHandler(context=_CTX),
)

Q3_2023_ANCHOR_DATE = "2023-09-28"
DEFAULT_START_DATE = "2023-12-01"
ALL_A_FF_RATIO = 0.495

STYLE_LABELS = (
    ("large", "大盘蓝筹"),
    ("mid", "中盘平衡"),
    ("small", "小盘流动性"),
    ("tech", "双创硬科技"),
)


def _atomic_write_json(path: Path, data: Any, indent: Optional[int] = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":") if indent is None else None, indent=indent)
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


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


# ---------------------------------------------------------------------------
# 1. 上交所缓存导入与补拉
# ---------------------------------------------------------------------------

def import_phase1_sse_cache() -> int:
    """将第一阶段已验证的 736 日上交所原始缓存秒级导入 penetration_cache/sse/。"""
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
    last_err = ""
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(SSE_URL % date_iso, headers=SSE_HDR)
            with _NO_PROXY_OPENER.open(req, timeout=25) as resp:
                raw = resp.read()
            js = json.loads(raw.decode("utf-8", "ignore"))
            rows = (js.get("pageHelp") or {}).get("data") or js.get("result") or []
            out: Dict[str, float] = {}
            for r in rows:
                code = str(r.get("SEC_CODE") or "").strip()
                if not code:
                    continue
                try:
                    out[code] = float(r["TOT_VOL"])
                except Exception:  # noqa: BLE001
                    continue
            if out:
                return out
            last_err = "empty_rows"
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}:{str(exc)[:80]}"
        time.sleep(min(10.0, 1.0 * (2.0**attempt)))
    raise RuntimeError(f"SSE fetch failed {date_iso}: {last_err}")


def ensure_sse_cache(dates: List[str], max_workers: int = 5) -> Dict[str, Any]:
    """确保所有目标日期的上交所官方份额都在本地缓存中。"""
    imported = import_phase1_sse_cache()
    todo: List[str] = []
    cached = 0
    for d in dates:
        p = CACHE_SSE_DIR / f"{d}.json"
        if p.is_file() and p.stat().st_size > 100:
            cached += 1
        else:
            todo.append(d)
    print(f"[SSE] total={len(dates)}, imported={imported}, cached={cached}, todo={len(todo)}", flush=True)
    if not todo:
        return {"total": len(dates), "cached": cached, "fetched": 0, "failed": []}

    fetched = 0
    failed: List[str] = []

    def _worker(date_iso: str) -> Tuple[str, bool, str]:
        try:
            data = fetch_sse_day_raw(date_iso, max_retries=4)
            payload = {
                "date": date_iso,
                "source": "sse.commonQuery",
                "unit": "万份 (TOT_VOL, ÷1e4=亿份)",
                "count": len(data),
                "tot_vol_wan": data,
            }
            _atomic_write_json(CACHE_SSE_DIR / f"{date_iso}.json", payload)
            return date_iso, True, str(len(data))
        except Exception as exc:  # noqa: BLE001
            return date_iso, False, str(exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [pool.submit(_worker, d) for d in todo]
        for fut in concurrent.futures.as_completed(futs):
            d, ok, info = fut.result()
            if ok:
                fetched += 1
            else:
                failed.append(d)
                print(f"[SSE] FAIL {d}: {info}", flush=True)
    return {"total": len(dates), "cached": cached, "fetched": fetched, "failed": sorted(failed)}


def load_sse_cache(dates: List[str]) -> Dict[str, Dict[str, float]]:
    """读取本地上交所缓存 → {YYYY-MM-DD: {code: shares_yi}}。"""
    out: Dict[str, Dict[str, float]] = {}
    for d in dates:
        p = CACHE_SSE_DIR / f"{d}.json"
        if not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            tv = doc.get("tot_vol_wan") or {}
            out[d] = {str(c): float(v) / 1e4 for c, v in tv.items()}
        except Exception:  # noqa: BLE001
            continue
    return out


# ---------------------------------------------------------------------------
# 2. 深交所不可变日归档读取
# ---------------------------------------------------------------------------

def load_szse_archives() -> Dict[str, Dict[str, float]]:
    """读取深交所不可变日归档（先读 data/panel/etf_share_szse，再以 penetration_cache/szse 中 scsj_fund_jjgm 覆盖）→ {YYYY-MM-DD: {code: shares_yi}}。"""
    out: Dict[str, Dict[str, float]] = {}
    for arch_dir in (SZSE_ARCHIVE_DIR, CACHE_SZSE_DIR):
        if not arch_dir.is_dir():
            continue
        for p in sorted(arch_dir.glob("*.json")):
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
                d = doc.get("date")
                shares = doc.get("shares_yi")
                if d and isinstance(shares, dict):
                    out[d] = {str(k): float(v) for k, v in shares.items()}
            except Exception:  # noqa: BLE001
                continue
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
    letters = "".join(ch for ch in ref if ch.isalpha()).upper()
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def _parse_szse_xlsx(xlsx_bytes: bytes) -> Dict[str, float]:
    """纯标准库 zipfile + xml 解析深交所 CATALOGID=1945 xlsx → {code: shares_yi}。"""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as zf:
        shared: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root_ss = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root_ss.findall("m:si", ns):
                parts = [t.text or "" for t in si.findall(".//m:t", ns)]
                shared.append("".join(parts))

        sheet_name = "xl/worksheets/sheet1.xml"
        if sheet_name not in zf.namelist():
            cands = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet"))
            if not cands:
                raise RuntimeError("深交所 xlsx 缺少 worksheet")
            sheet_name = cands[0]
        root = ET.fromstring(zf.read(sheet_name))

    rows_parsed: List[Dict[int, str]] = []
    for row_el in root.findall(".//m:sheetData/m:row", ns):
        cells: Dict[int, str] = {}
        for col_pos, c_el in enumerate(row_el.findall("m:c", ns)):
            ref = c_el.attrib.get("r") or ""
            ci = _col_index_from_ref(ref) if ref else col_pos
            ctype = c_el.attrib.get("t", "")
            val = ""
            if ctype == "inlineStr":
                val = "".join(t.text or "" for t in c_el.findall(".//m:t", ns))
            elif ctype == "s":
                v_el = c_el.find("m:v", ns)
                if v_el is not None and v_el.text is not None:
                    idx = int(v_el.text)
                    val = shared[idx] if 0 <= idx < len(shared) else ""
            else:
                v_el = c_el.find("m:v", ns)
                if v_el is not None and v_el.text is not None:
                    val = v_el.text
            cells[ci] = val.strip()
        if cells:
            rows_parsed.append(cells)

    if not rows_parsed:
        raise RuntimeError("深交所 xlsx 内容为空")

    header = rows_parsed[0]
    code_col = next((i for i, v in header.items() if "代码" in v), 0)
    vol_col = next((i for i, v in header.items() if "规模" in v or "份" in v), 3)

    out: Dict[str, float] = {}
    for row in rows_parsed[1:]:
        code = row.get(code_col, "").strip()
        raw_vol = row.get(vol_col, "").replace(",", "").strip()
        if len(code) == 6 and code.isdigit() and raw_vol:
            try:
                out[code] = float(raw_vol) / 1e8  # 份 → 亿份
            except ValueError:
                continue
    return out


def _save_szse_archive(
    official_date: str,
    shares_yi: Dict[str, float],
    archive_dir: Path,
    source: str = "szse.CATALOGID=1945",
) -> Path:
    archive_dir.mkdir(parents=True, exist_ok=True)
    path = archive_dir / f"{official_date.replace('-', '')}.json"
    payload = {
        "date": official_date,
        "source": source,
        "unit": "亿份",
        "count": len(shares_yi),
        "fetched_at": dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "shares_yi": {k: round(v, 4) for k, v in sorted(shares_yi.items())},
    }
    _atomic_write_json(path, payload, indent=1)
    return path


def _parse_szse_hist_xlsx(xlsx_bytes: bytes) -> Dict[str, Dict[str, float]]:
    """纯标准库解析深交所 CATALOGID=scsj_fund_jjgm 历史基金规模 xlsx → {YYYY-MM-DD: {code6: shares_yi}}。"""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as zf:
        shared: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root_ss = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root_ss.findall("m:si", ns):
                parts = [t.text or "" for t in si.findall(".//m:t", ns)]
                shared.append("".join(parts))

        sheet_name = "xl/worksheets/sheet1.xml"
        if sheet_name not in zf.namelist():
            cands = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet"))
            if not cands:
                raise RuntimeError("深交所 scsj_fund_jjgm xlsx 缺少 worksheet")
            sheet_name = cands[0]
        root = ET.fromstring(zf.read(sheet_name))

    rows_parsed: List[Dict[int, str]] = []
    for row_el in root.findall(".//m:sheetData/m:row", ns):
        cells: Dict[int, str] = {}
        for col_pos, c_el in enumerate(row_el.findall("m:c", ns)):
            ref = c_el.attrib.get("r") or ""
            ci = _col_index_from_ref(ref) if ref else col_pos
            ctype = c_el.attrib.get("t", "")
            val = ""
            if ctype == "inlineStr":
                val = "".join(t.text or "" for t in c_el.findall(".//m:t", ns))
            elif ctype == "s":
                v_el = c_el.find("m:v", ns)
                if v_el is not None and v_el.text is not None:
                    idx = int(v_el.text)
                    val = shared[idx] if 0 <= idx < len(shared) else ""
            else:
                v_el = c_el.find("m:v", ns)
                if v_el is not None and v_el.text is not None:
                    val = v_el.text
            cells[ci] = val.strip()
        if cells:
            rows_parsed.append(cells)

    if len(rows_parsed) < 2:
        return {}

    header = rows_parsed[0]
    date_col = next((i for i, v in header.items() if "日期" in v), 0)
    code_col = next((i for i, v in header.items() if "代码" in v), 1)
    vol_col = next((i for i, v in header.items() if "规模" in v or "份" in v), 3)
    vol_hdr = str(header.get(vol_col, ""))
    # 按列头单位动态换算为亿份：含「万份」÷1e4，否则默认「(份)」÷1e8
    divisor = 1e4 if "万份" in vol_hdr else 1e8

    by_date: Dict[str, Dict[str, float]] = {}
    for row in rows_parsed[1:]:
        d_raw = row.get(date_col, "").strip()
        code = row.get(code_col, "").strip()
        raw_vol = row.get(vol_col, "").replace(",", "").strip()
        if not _DATE_ISO_RE.match(d_raw) or len(code) != 6 or not code.isdigit() or not raw_vol:
            continue
        try:
            v = float(raw_vol) / divisor
        except ValueError:
            continue
        if v >= 0:
            by_date.setdefault(d_raw, {})[code] = v
    return by_date


def fetch_szse_hist_range(start_iso: str, end_iso: str, max_retries: int = 3) -> Dict[str, Dict[str, float]]:
    """拉取深交所 scsj_fund_jjgm 指定区间（须 ≤6 个月）全部 ETF 官方日度份额。"""
    url = SZSE_HIST_XLSX_URL % (start_iso, end_iso)
    last_err = ""
    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(url, headers=SZSE_HDR)
            with _NO_PROXY_OPENER.open(req, timeout=30) as resp:
                raw = resp.read()
            if len(raw) > 200 and raw[:2] == b"PK":
                return _parse_szse_hist_xlsx(raw)
            last_err = f"non_xlsx_len={len(raw)}"
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}:{str(exc)[:80]}"
        time.sleep(min(8.0, 1.0 * (2.0**attempt)))
    raise RuntimeError(f"SZSE scsj_fund_jjgm fetch failed {start_iso}..{end_iso}: {last_err}")


def _half_month_chunks(dates: List[str]) -> List[Tuple[str, str]]:
    """将缺失日期列表归并为自然半月分块（每块 01..15 或 16..月末），兼顾速度与行数上限。"""
    chunks: Dict[Tuple[int, int, int], Tuple[str, str]] = {}
    for d in sorted(set(dates)):
        dt_obj = dt.date.fromisoformat(d)
        half = 0 if dt_obj.day <= 15 else 1
        key = (dt_obj.year, dt_obj.month, half)
        if key not in chunks:
            if half == 0:
                s = dt.date(dt_obj.year, dt_obj.month, 1).isoformat()
                e = dt.date(dt_obj.year, dt_obj.month, 15).isoformat()
            else:
                s = dt.date(dt_obj.year, dt_obj.month, 16).isoformat()
                if dt_obj.month == 12:
                    next_m = dt.date(dt_obj.year + 1, 1, 1)
                else:
                    next_m = dt.date(dt_obj.year, dt_obj.month + 1, 1)
                e = (next_m - dt.timedelta(days=1)).isoformat()
            chunks[key] = (s, e)
    return [chunks[k] for k in sorted(chunks.keys())]


def ensure_szse_cache(dates: List[str], max_workers: int = 4) -> Dict[str, Any]:
    """确保所有目标交易日的深交所官方历史份额（scsj_fund_jjgm）均已缓存至 penetration_cache/szse/。"""
    CACHE_SZSE_DIR.mkdir(parents=True, exist_ok=True)
    todo: List[str] = []
    cached = 0
    for d in dates:
        p = CACHE_SZSE_DIR / f"{d.replace('-', '')}.json"
        ok_cached = False
        if p.is_file() and p.stat().st_size > 200:
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
                if doc.get("source") == "szse.scsj_fund_jjgm" and int(doc.get("count") or 0) >= SZSE_HIST_MIN_COUNT:
                    ok_cached = True
            except Exception:  # noqa: BLE001
                ok_cached = False
        if ok_cached:
            cached += 1
        else:
            todo.append(d)

    chunks = _half_month_chunks(todo)
    print(f"[SZSE] total={len(dates)}, cached={cached}, todo={len(todo)}, chunks={len(chunks)}", flush=True)
    if not chunks:
        return {"total": len(dates), "cached": cached, "fetched_days": 0, "failed_chunks": []}

    fetched_days = 0
    failed_chunks: List[str] = []

    def _worker(span: Tuple[str, str]) -> Tuple[Tuple[str, str], bool, int, str]:
        s_iso, e_iso = span
        try:
            by_date = fetch_szse_hist_range(s_iso, e_iso, max_retries=3)
            saved = 0
            for d_iso, sh_map in sorted(by_date.items()):
                if len(sh_map) >= SZSE_HIST_MIN_COUNT:
                    _save_szse_archive(d_iso, sh_map, CACHE_SZSE_DIR, source="szse.scsj_fund_jjgm")
                    saved += 1
            return span, True, saved, ""
        except Exception as exc:  # noqa: BLE001
            return span, False, 0, str(exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [pool.submit(_worker, sp) for sp in chunks]
        for fut in concurrent.futures.as_completed(futs):
            sp, ok, saved, err = fut.result()
            if ok:
                fetched_days += saved
            else:
                failed_chunks.append(f"{sp[0]}..{sp[1]}")
                print(f"[SZSE] FAIL {sp[0]}..{sp[1]}: {err}", flush=True)
    print(f"[SZSE] done fetched_days={fetched_days}, failed_chunks={len(failed_chunks)}", flush=True)
    return {"total": len(dates), "cached": cached, "fetched_days": fetched_days, "failed_chunks": sorted(failed_chunks)}


def fetch_szse_latest_standalone(archive_dir: Optional[Path] = None) -> Tuple[str, Dict[str, float]]:
    """纯标准库拉取深交所 CATALOGID=1945 官方全量份额，锁定 metadata.subname 归属日并按日归档。"""
    target_dir = archive_dir or CACHE_SZSE_DIR
    official_date: Optional[str] = None
    last_err = ""
    for attempt in range(3):
        try:
            req = urllib.request.Request(SZSE_META_URL, headers=SZSE_HDR)
            raw = _NO_PROXY_OPENER.open(req, timeout=20).read()
            js = json.loads(raw.decode("utf-8", "ignore"))
            sub = str(((js[0] if js else {}).get("metadata") or {}).get("subname") or "").strip()
            if _DATE_ISO_RE.match(sub):
                dt.date.fromisoformat(sub)
                official_date = sub
                break
            last_err = f"invalid_subname:{sub!r}"
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}:{str(exc)[:60]}"
        time.sleep((1.0, 2.5, 5.0)[attempt])
    if not official_date:
        raise RuntimeError(f"取深交所官方份额元数据日期失败（{last_err}）")

    shares: Optional[Dict[str, float]] = None
    last_x = ""
    for attempt in range(3):
        try:
            req = urllib.request.Request(SZSE_XLSX_URL, headers=SZSE_HDR)
            xlsx_bytes = _NO_PROXY_OPENER.open(req, timeout=30).read()
            parsed = _parse_szse_xlsx(xlsx_bytes)
            if len(parsed) >= SZSE_MIN_COUNT:
                shares = parsed
                break
            last_x = f"too_few_rows:{len(parsed)}"
        except Exception as exc:  # noqa: BLE001
            last_x = f"{type(exc).__name__}:{str(exc)[:60]}"
        time.sleep((1.0, 2.5, 5.0)[attempt])
    if not shares:
        raise RuntimeError(f"取深交所官方份额 xlsx 失败（{last_x}）")

    _save_szse_archive(official_date, shares, target_dir)
    return official_date, shares


# ---------------------------------------------------------------------------
# 3. eltdx 不复权收盘价与指数日线（含 2023-09-28 锚点）
# ---------------------------------------------------------------------------

def load_or_fetch_prices(
    registry: Dict[str, Any],
    start_date: str = "2023-09-20",
    end_date: Optional[str] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """用 eltdx 拉取全部 142 只 ETF（不复权）与 11 只指数日线。"""
    if CACHE_PRICES_PATH.is_file() and not force:
        cached = json.loads(CACHE_PRICES_PATH.read_text(encoding="utf-8"))
        cached_last = cached.get("last_date", "")
        if end_date is None or (cached_last and cached_last >= end_date):
            # Verify all codes exist
            need_codes = set()
            for idx in registry["indices"]:
                if idx.get("tdx_code"):
                    need_codes.add(idx["tdx_code"])
                for c in idx["sh_etfs"]:
                    need_codes.add(f"sh{c}")
                for c in idx["sz_etfs"]:
                    need_codes.add(f"sz{c}")
            need_codes.add("sh880008")
            if need_codes.issubset(set(cached.get("symbols", {}).keys())):
                return cached

    from eltdx import TdxClient

    client = TdxClient()
    all_syms: List[str] = ["sh880008"]
    seen = {"sh880008"}
    for idx in registry["indices"]:
        tc = idx.get("tdx_code")
        if tc and tc not in seen:
            all_syms.append(tc)
            seen.add(tc)
        for c in idx["sh_etfs"]:
            sym = f"sh{c}"
            if sym not in seen:
                all_syms.append(sym)
                seen.add(sym)
        for c in idx["sz_etfs"]:
            sym = f"sz{c}"
            if sym not in seen:
                all_syms.append(sym)
                seen.add(sym)

    print(f"[eltdx] fetching unadjusted daily bars for {len(all_syms)} symbols...", flush=True)
    t0 = time.perf_counter()
    symbols_out: Dict[str, Dict[str, Dict[str, float]]] = {}
    for sym in all_syms:
        try:
            ks = client.bars.get(sym, period="day", count=800)
            recs: Dict[str, Dict[str, float]] = {}
            for b in ks.bars:
                d = b.time.strftime("%Y-%m-%d")
                if d < start_date:
                    continue
                if end_date and d > end_date:
                    continue
                recs[d] = {
                    "close": round(float(b.close), 4),
                    "amount": round(float(b.amount), 2),
                }
            symbols_out[sym] = recs
        except Exception as exc:  # noqa: BLE001
            print(f"[eltdx] WARN {sym}: {exc}", flush=True)
            symbols_out[sym] = {}

    hs300_dates = sorted(symbols_out.get("sh000300", {}).keys())
    last_date = hs300_dates[-1] if hs300_dates else ""
    doc = {
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "eltdx.bars.get(period='day', unadjusted)",
        "last_date": last_date,
        "count": len(symbols_out),
        "symbols": symbols_out,
    }
    _atomic_write_json(CACHE_PRICES_PATH, doc)
    print(f"[eltdx] done {len(symbols_out)} symbols in {time.perf_counter() - t0:.1f}s (last={last_date})", flush=True)
    return doc


# ---------------------------------------------------------------------------
# 4. 东财 RPTA_RZRQ_LSHJ 全A 流通市值 LTSZ
# ---------------------------------------------------------------------------

def load_or_fetch_em_ltsz(force: bool = False) -> Dict[str, float]:
    """拉取/缓存东财 RPTA_RZRQ_LSHJ 全A 流通市值 LTSZ（亿元）→ {YYYY-MM-DD: ltsz_yi}。"""
    if CACHE_LTSZ_PATH.is_file() and not force:
        doc = json.loads(CACHE_LTSZ_PATH.read_text(encoding="utf-8"))
        if doc.get("ltsz_yi") and len(doc["ltsz_yi"]) > 500:
            return doc["ltsz_yi"]

    ltsz_yi: Dict[str, float] = {}
    for page in (1, 2):
        url = (
            "https://datacenter-web.eastmoney.com/api/data/v1/get"
            f"?reportName=RPTA_RZRQ_LSHJ&columns=DIM_DATE,LTSZ&pageNumber={page}"
            "&pageSize=500&sortColumns=DIM_DATE&sortTypes=-1"
        )
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, headers=EM_DATA_HDR)
                raw = _NO_PROXY_OPENER.open(req, timeout=20).read().decode("utf-8", "ignore")
                rows = ((json.loads(raw).get("result") or {}).get("data")) or []
                for r in rows:
                    d = str(r.get("DIM_DATE") or "")[:10]
                    v = r.get("LTSZ")
                    if len(d) == 10 and v is not None:
                        ltsz_yi[d] = round(float(v) / 1e8, 2)
                break
            except Exception as exc:  # noqa: BLE001
                if attempt == 2:
                    print(f"[EM LTSZ] WARN page {page}: {exc}", flush=True)
                time.sleep(1.0 * (attempt + 1))

    if ltsz_yi:
        _atomic_write_json(CACHE_LTSZ_PATH, {
            "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "source": "eastmoney.RPTA_RZRQ_LSHJ::LTSZ",
            "count": len(ltsz_yi),
            "ltsz_yi": dict(sorted(ltsz_yi.items())),
        })
        print(f"[EM LTSZ] fetched {len(ltsz_yi)} days ({min(ltsz_yi)}..{max(ltsz_yi)})", flush=True)
    return ltsz_yi


# ---------------------------------------------------------------------------
# 5. 东财 gmbd 深市 ETF 季度锚点
# ---------------------------------------------------------------------------

def fetch_gmbd_one(code: str) -> List[Dict[str, Any]]:
    url = f"https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=gmbd&code={code}&mode=0"
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=EM_HDR)
            raw = _NO_PROXY_OPENER.open(req, timeout=15).read().decode("utf-8", "ignore")
            rows: List[Dict[str, Any]] = []
            for tr in re.findall(r"<tr>(.*?)</tr>", raw, flags=re.S):
                tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)
                if len(tds) >= 5:
                    d = re.sub(r"<[^>]+>", "", tds[0]).strip()
                    if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
                        sh = _parse_float(tds[3])
                        nav = _parse_float(tds[4])
                        if sh is not None and d[5:] in ("03-31", "06-30", "09-30", "12-31"):
                            rows.append({"date": d, "end_shares_yi": sh, "net_asset_yi": nav})
            rows.sort(key=lambda x: x["date"])
            return rows
        except Exception:  # noqa: BLE001
            time.sleep(0.8 * (attempt + 1))
    return []


def load_or_fetch_gmbd(registry: Dict[str, Any], force: bool = False) -> Dict[str, List[Dict[str, Any]]]:
    """拉取/缓存所有深市 ETF 的东财 gmbd 季度锚点。"""
    sz_codes: List[str] = []
    for idx in registry["indices"]:
        for c in idx["sz_etfs"]:
            if c not in sz_codes:
                sz_codes.append(c)

    cached: Dict[str, List[Dict[str, Any]]] = {}
    if CACHE_GMBD_PATH.is_file() and not force:
        doc = json.loads(CACHE_GMBD_PATH.read_text(encoding="utf-8"))
        cached = doc.get("gmbd") or {}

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
            except Exception as exc:  # noqa: BLE001
                print(f"[EM gmbd] WARN {c}: {exc}", flush=True)
                cached[c] = []

    _atomic_write_json(CACHE_GMBD_PATH, {
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "eastmoney.fundf10.gmbd",
        "count": len(cached),
        "gmbd": cached,
    })
    print(f"[EM gmbd] done {len(todo)} ETFs in {time.perf_counter() - t0:.1f}s", flush=True)
    return cached


# ---------------------------------------------------------------------------
# 6. C 级 .cah 7709 L2 主力资金辅线（sz159915）
# ---------------------------------------------------------------------------

def load_or_fetch_cah_l2_159915(start_date: str, end_date: str, force: bool = False) -> Dict[str, Any]:
    """拉取/缓存 sz159915 7709 .cah L2 主力资金代理序列。"""
    if CACHE_L2_PATH.is_file() and not force:
        doc = json.loads(CACHE_L2_PATH.read_text(encoding="utf-8"))
        if doc.get("series"):
            return doc

    tools_l2_dir = WS / "Hubagent" / "01" / "_tools"
    if not tools_l2_dir.is_dir():
        return {
            "code": "159915",
            "name": "创业板ETF易方达",
            "note": "独立模式无 7709 .cah L2 辅线",
            "series": [],
        }

    tools_l2 = str(tools_l2_dir)
    if tools_l2 not in sys.path:
        sys.path.insert(0, tools_l2)
    try:
        import l2_mf  # noqa: PLC0415

        blob = l2_mf.fetch_cah_live("sz", "159915", records=1400)
        recs = _parse_cah_88b(blob)
    except Exception as exc:  # noqa: BLE001
        print(f"[L2 .cah] WARN sz159915 fetch failed: {exc}", flush=True)
        if CACHE_L2_PATH.is_file():
            return json.loads(CACHE_L2_PATH.read_text(encoding="utf-8"))
        return {
            "code": "159915",
            "name": "创业板ETF易方达",
            "note": "7709 .cah L2主力资金暂不可用",
            "series": [],
        }

    rows: List[Dict[str, Any]] = []
    cum_yi = 0.0
    for r in recs:
        d = r["date"]
        if d < start_date or d > end_date:
            continue
        main_yi = round(r["main_wan"] / 1e4, 3)
        cum_yi = round(cum_yi + main_yi, 3)
        rows.append({
            "d": d,
            "main_yi": main_yi,
            "zc_pct": round(r["zc_pct"], 2),
            "cum_yi": cum_yi,
        })

    doc = {
        "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "code": "159915",
        "name": "创业板ETF易方达",
        "note": "7709 .cah L2主力资金日频代理（亿元，仅作情绪与资金流辅线，不替代真实份额）",
        "series": rows,
    }
    _atomic_write_json(CACHE_L2_PATH, doc)
    print(f"[L2 .cah] sz159915 fetched {len(rows)} days", flush=True)
    return doc


def _parse_cah_88b(blob: bytes) -> List[Dict[str, Any]]:
    """逐字节按 l2_mf.py 公式解析 88B .cah 记录。"""
    import struct

    n = len(blob) // 88
    out: List[Dict[str, Any]] = []
    for i in range(n):
        off = i * 88
        d_int, _vol, amt = struct.unpack_from("<IIf", blob, off)
        if amt <= 0 or d_int < 19900101:
            continue
        ds = str(d_int)
        d_iso = f"{ds[:4]}-{ds[4:6]}-{ds[6:8]}"
        b_seg = struct.unpack_from("<16H", blob, off + 0x2C)
        if sum(b_seg) <= 0:
            continue
        # B 段还原 = u16 * amt / 50000
        def _amo(row: int, col: int) -> float:
            return b_seg[row * 4 + col] * amt / 50000.0

        main_buy = (_amo(0, 0) - _amo(0, 1)) + 0.20 * (_amo(1, 0) - _amo(1, 1))
        act_buy = (
            (_amo(0, 2) - _amo(0, 3))
            + 0.30 * (_amo(1, 2) - _amo(1, 3))
            + 0.20 * ((_amo(2, 2) - _amo(2, 3)) + (_amo(3, 2) - _amo(3, 3)))
        )
        net_yuan = 0.30 * main_buy + 0.70 * act_buy
        out.append({
            "date": d_iso,
            "main_wan": net_yuan * 1e-4,
            "zc_pct": net_yuan / amt * 100.0,
        })
    out.sort(key=lambda x: x["date"])
    return out


# ---------------------------------------------------------------------------
# 7. 核心计算引擎（市值比值缩放 + 单日拆合股自动修复 + C级诚实口径 + 全A + 哨兵）
# ---------------------------------------------------------------------------

def detect_split_day_price_mults(
    codes: List[str],
    dates: List[str],
    exchange_shares: Dict[str, Dict[str, float]],
    prices: Dict[str, Dict[str, Dict[str, float]]],
    prefix: str = "sh",
) -> Dict[Tuple[str, str], float]:
    """检测全市场沪/深 ETF 份额折算/合并导致的一日价格-份额错位（如 510310 2024-09-20 2合1）。"""
    mults: Dict[Tuple[str, str], float] = {}
    for c in codes:
        sym = f"{prefix}{c}"
        p_map = prices.get(sym) or {}
        for i in range(1, len(dates) - 1):
            d_prev, d_cur, d_next = dates[i - 1], dates[i], dates[i + 1]
            p_cur = (p_map.get(d_cur) or {}).get("close")
            p_next = (p_map.get(d_next) or {}).get("close")
            sh_prev = (exchange_shares.get(d_prev) or {}).get(c, 0.0)
            sh_cur = (exchange_shares.get(d_cur) or {}).get(c, 0.0)
            if p_cur and p_next and sh_prev > 0 and sh_cur > 0:
                px_jump = p_next / p_cur
                sh_jump = sh_cur / sh_prev
                if (px_jump > 1.75 and sh_jump < 0.62) or (px_jump < 0.58 and sh_jump > 1.75):
                    mult = round(px_jump) if px_jump > 1 else (1.0 / round(1.0 / px_jump))
                    mults[(c, d_cur)] = float(mult)
    return mults


def _compute_latest_summary(
    series: List[Dict[str, Any]],
    latest_sh_aum: float,
    latest_sz_aum: float,
    latest_denom: float,
) -> Dict[str, Any]:
    if not series:
        return {}
    last = series[-1]
    p_vals = [x["p"] for x in series if x.get("p") is not None]
    p_cur = last["p"]

    def _chg(k: int) -> Optional[float]:
        if len(series) > k and series[-1 - k].get("p") is not None and p_cur is not None:
            return round(p_cur - series[-1 - k]["p"], 4)
        return None

    # For C-grade sparse series (mostly quarterly), only compute 1d chg if consecutive recent official days
    is_sparse = len(series) < 60
    if is_sparse:
        chg_1d = None
        if len(series) >= 2 and not series[-1].get("anchor") and not series[-2].get("anchor"):
            chg_1d = round(series[-1]["p"] - series[-2]["p"], 4)
        chg_5d = None
        chg_20d = None
    else:
        chg_1d = _chg(1)
        chg_5d = _chg(5)
        chg_20d = _chg(20)

    max_pt = max(series, key=lambda x: x["p"])
    min_pt = min(series, key=lambda x: x["p"])
    pctile = round(sum(1 for v in p_vals if v <= p_cur) / len(p_vals) * 100.0, 1) if p_vals else 0.0

    return {
        "date": last["d"],
        "pen_pct": round(p_cur, 4),
        "chg_1d_pp": chg_1d,
        "chg_5d_pp": chg_5d,
        "chg_20d_pp": chg_20d,
        "pen_sh_pct": round(last["p_sh"], 4) if last.get("p_sh") is not None else None,
        "pen_alt_pct": round(last["p_alt"], 4) if last.get("p_alt") is not None else None,
        "aum_yi": round(last["aum"], 2),
        "sh_aum_yi": round(latest_sh_aum, 2),
        "sz_aum_yi": round(latest_sz_aum, 2),
        "denom_yi": round(latest_denom, 2),
        "index_close": round(last["idx"], 2) if last.get("idx") is not None else None,
        "max_3y": {"val": round(max_pt["p"], 4), "date": max_pt["d"]},
        "min_3y": {"val": round(min_pt["p"], 4), "date": min_pt["d"]},
        "pctile_3y": pctile,
    }


def _build_index_daily_mv(
    idx_cfg: Dict[str, Any],
    all_dates: List[str],
    calc_dates: List[str],
    sse_shares: Dict[str, Dict[str, float]],
    szse_official: Dict[str, Dict[str, float]],
    prices: Dict[str, Dict[str, Dict[str, float]]],
    gmbd: Dict[str, List[Dict[str, Any]]],
    split_mults: Dict[Tuple[str, str], float],
    sz_split_mults: Optional[Dict[Tuple[str, str], float]] = None,
) -> Dict[str, Any]:
    """为单只指数构建逐日沪市/深市规模与穿透率序列。

    A 级双所官档：沪市走上交所 commonQuery，深市走深交所 scsj_fund_jjgm 全3年日频份额直出（并做单日拆合股保护）；
    极少数离网缺日自动回退东财 gmbd 锚点；若存在 C 级指数则仍严守仅输出季报锚点+官档日频、绝不伪造。
    """
    sz_split = sz_split_mults or {}
    grade = idx_cfg["precision_grade"]
    sh_codes = idx_cfg["sh_etfs"]
    sz_codes = idx_cfg["sz_etfs"]
    tdx_code = idx_cfg.get("tdx_code")
    div_ff = idx_cfg.get("div_ff")
    div_adj = idx_cfg.get("div_adj")

    # 1) 沪市逐日精确规模（亿元）——含 Q3_2023_ANCHOR_DATE 供比值锚定
    sh_mv_daily: Dict[str, float] = {}
    for d in all_dates:
        tot = 0.0
        day_sh = sse_shares.get(d) or {}
        for c in sh_codes:
            sh = day_sh.get(c, 0.0)
            p_rec = (prices.get(f"sh{c}") or {}).get(d)
            if sh > 0 and p_rec:
                px = p_rec["close"] * split_mults.get((c, d), 1.0)
                tot += sh * px
        sh_mv_daily[d] = tot

    # 2) 深市逐日规模重建（区分 A/B vs C）
    date_objs = {d: dt.date.fromisoformat(d) for d in all_dates}
    sz_mv_daily: Dict[str, float] = {d: 0.0 for d in calc_dates}
    sz_anchor_dates: set[str] = set()
    # For C-grade: exact quarterly anchor totals on quarter-end trade dates
    c_quarter_mv: Dict[str, float] = {}

    if sz_codes:
        if grade in ("A", "B") and sh_codes:
            # B 级（及含少量深市的 A 级如 000906）：按沪市市值（亿元）比值线性插值缩放！
            for c in sz_codes:
                p_map = prices.get(f"sz{c}") or {}
                first_px_date = min(p_map.keys()) if p_map else "2099-01-01"
                pts: List[Tuple[dt.date, float]] = []
                seen_t: set[str] = set()

                for item in gmbd.get(c) or []:
                    qd = item["date"]
                    sh_yi = item.get("end_shares_yi")
                    if not qd or sh_yi is None or qd < "2023-09-30":
                        continue
                    t_anc = Q3_2023_ANCHOR_DATE if qd == "2023-09-30" else _nearest_le_date(calc_dates, qd)
                    if not t_anc or t_anc in seen_t:
                        continue
                    if qd < first_px_date and qd != "2023-09-30":
                        continue
                    if qd == "2023-09-30" and first_px_date > DEFAULT_START_DATE:
                        continue
                    sh_base_mv = sh_mv_daily.get(t_anc, 0.0)
                    if sh_base_mv <= 0:
                        continue
                    px = (p_map.get(t_anc) or {}).get("close")
                    if px and px > 0:
                        sz_mv_anc = float(sh_yi) * px
                    elif item.get("net_asset_yi"):
                        sz_mv_anc = float(item["net_asset_yi"])
                    else:
                        continue
                    seen_t.add(t_anc)
                    sz_anchor_dates.add(t_anc)
                    pts.append((dt.date.fromisoformat(t_anc), sz_mv_anc / sh_base_mv))

                # 叠加深交所官方日归档锚点
                for off_d in sorted(szse_official.keys()):
                    if off_d in sh_mv_daily and sh_mv_daily[off_d] > 0 and c in szse_official[off_d]:
                        px = (p_map.get(off_d) or {}).get("close")
                        if px and px > 0:
                            pts.append((dt.date.fromisoformat(off_d), szse_official[off_d][c] * px / sh_mv_daily[off_d]))

                pts.sort(key=lambda x: x[0])

                for d in calc_dates:
                    if d < first_px_date:
                        continue
                    p_rec = p_map.get(d)
                    if not p_rec:
                        continue
                    if d in szse_official and c in szse_official[d]:
                        sz_mv_daily[d] += szse_official[d][c] * p_rec["close"] * sz_split.get((c, d), 1.0)
                        continue
                    if not pts:
                        continue
                    cur_dt = date_objs[d]
                    base_mv = sh_mv_daily.get(d, 0.0)
                    if cur_dt <= pts[0][0]:
                        ratio = pts[0][1]
                    elif cur_dt >= pts[-1][0]:
                        ratio = pts[-1][1]
                    else:
                        ratio = pts[-1][1]
                        for k in range(len(pts) - 1):
                            d0, r0 = pts[k]
                            d1, r1 = pts[k + 1]
                            if d0 <= cur_dt <= d1:
                                span = (d1 - d0).days
                                w = (cur_dt - d0).days / span if span > 0 else 0.0
                                ratio = r0 + w * (r1 - r0)
                                break
                    sz_mv_daily[d] += base_mv * ratio
        else:
            # C 级纯深市（399006.SZ / 399330.SZ）：
            # - 严格记录每个标准季末锚点的真实规模（供自身 series 输出 anchor=true）
            # - 同时计算仅用于 all_a 总和的平滑日度参考规模（季报份额线性插值 × 日收盘价，2026-12-10 起官方精确值）
            #   （注：C 级自身 series 绝不使用该插值！）
            for c in sz_codes:
                p_map = prices.get(f"sz{c}") or {}
                first_px_date = min(p_map.keys()) if p_map else "2099-01-01"
                q_pts: List[Tuple[dt.date, float]] = []
                for item in gmbd.get(c) or []:
                    qd = item["date"]
                    sh_yi = item.get("end_shares_yi")
                    if not qd or sh_yi is None or qd < "2023-09-30":
                        continue
                    t_anc = Q3_2023_ANCHOR_DATE if qd == "2023-09-30" else _nearest_le_date(calc_dates, qd)
                    if not t_anc:
                        continue
                    px = (p_map.get(t_anc) or {}).get("close")
                    if t_anc in calc_dates and px and px > 0:
                        c_quarter_mv[t_anc] = c_quarter_mv.get(t_anc, 0.0) + float(sh_yi) * px
                        sz_anchor_dates.add(t_anc)
                    q_pts.append((dt.date.fromisoformat(t_anc), float(sh_yi)))
                for off_d in sorted(szse_official.keys()):
                    if c in szse_official[off_d]:
                        q_pts.append((dt.date.fromisoformat(off_d), szse_official[off_d][c]))
                q_pts.sort(key=lambda x: x[0])

                for d in calc_dates:
                    if d < first_px_date:
                        continue
                    p_rec = p_map.get(d)
                    if not p_rec:
                        continue
                    if d in szse_official and c in szse_official[d]:
                        sz_mv_daily[d] += szse_official[d][c] * p_rec["close"] * sz_split.get((c, d), 1.0)
                        continue
                    if not q_pts:
                        continue
                    cur_dt = date_objs[d]
                    if cur_dt <= q_pts[0][0]:
                        sh_est = q_pts[0][1]
                    elif cur_dt >= q_pts[-1][0]:
                        sh_est = q_pts[-1][1]
                    else:
                        sh_est = q_pts[-1][1]
                        for k in range(len(q_pts) - 1):
                            d0, s0 = q_pts[k]
                            d1, s1 = q_pts[k + 1]
                            if d0 <= cur_dt <= d1:
                                span = (d1 - d0).days
                                w = (cur_dt - d0).days / span if span > 0 else 0.0
                                sh_est = s0 + w * (s1 - s0)
                                break
                    sz_mv_daily[d] += sh_est * p_rec["close"]

    # 3) 组装输出 series
    series: List[Dict[str, Any]] = []
    idx_prices = prices.get(tdx_code) or {} if tdx_code else {}
    total_mv_daily: Dict[str, float] = {}
    for d in calc_dates:
        total_mv_daily[d] = sh_mv_daily.get(d, 0.0) + sz_mv_daily.get(d, 0.0)

    if div_ff and tdx_code:
        if grade == "C":
            # C 级铁律：仅输出季报精确锚点 (anchor=true) + 深交所官方日频点 (anchor=false)
            valid_dates = sorted(set(c_quarter_mv.keys()) | (set(szse_official.keys()) & set(calc_dates)))
            for d in valid_dates:
                idx_rec = idx_prices.get(d)
                if not idx_rec or idx_rec["close"] <= 0:
                    continue
                idx_close = idx_rec["close"]
                denom_ff = idx_close * div_ff
                if d in szse_official:
                    aum = sz_mv_daily[d]
                    src = "official_szse"
                    is_anc = False
                else:
                    aum = c_quarter_mv[d]
                    src = "quarterly_anchor"
                    is_anc = True
                series.append({
                    "d": d,
                    "p": round(aum / denom_ff * 100.0, 4),
                    "p_sh": None,
                    "p_alt": None,
                    "aum": round(aum, 2),
                    "idx": round(idx_close, 2),
                    "src": src,
                    "anchor": is_anc,
                })
        else:
            for d in calc_dates:
                idx_rec = idx_prices.get(d)
                if not idx_rec or idx_rec["close"] <= 0:
                    continue
                idx_close = idx_rec["close"]
                denom_ff = idx_close * div_ff
                denom_adj = idx_close * div_adj if div_adj else denom_ff
                sh_mv = sh_mv_daily.get(d, 0.0)
                tot_mv = total_mv_daily[d]
                has_alt = bool(div_adj and abs(float(div_adj) - float(div_ff)) > 1e-6)
                if not sh_codes:
                    # 纯深市 A 级（如 399006.SZ 创业板指 / 399330.SZ 深证100）
                    src = "official_szse" if d in szse_official else "quarterly_anchor"
                    p_sh_val = None
                    is_anc = d not in szse_official
                elif grade == "A":
                    if not sz_codes:
                        src = "official_sse"
                    else:
                        src = "dual_official" if d in szse_official else "sse_plus_sz_mv_ratio"
                    p_sh_val = round(sh_mv / denom_ff * 100.0, 4)
                    is_anc = False
                else:
                    if d in szse_official:
                        src = "dual_official"
                    elif d in sz_anchor_dates:
                        src = "quarterly_anchor"
                    else:
                        src = "sse_plus_sz_mv_ratio"
                    p_sh_val = round(sh_mv / denom_ff * 100.0, 4)
                    is_anc = d in sz_anchor_dates
                series.append({
                    "d": d,
                    "p": round(tot_mv / denom_ff * 100.0, 4),
                    "p_sh": p_sh_val,
                    "p_alt": round(tot_mv / denom_adj * 100.0, 4) if has_alt else None,
                    "aum": round(tot_mv, 2),
                    "idx": round(idx_close, 2),
                    "src": src,
                    "anchor": is_anc,
                })

    return {
        "sh_mv_daily": sh_mv_daily,
        "sz_mv_daily": sz_mv_daily,
        "total_mv_daily": total_mv_daily,
        "series": series,
    }


def _build_top_etfs(
    idx_cfgs: List[Dict[str, Any]],
    last_date: str,
    prev_date: Optional[str],
    sse_shares: Dict[str, Dict[str, float]],
    szse_official: Dict[str, Dict[str, float]],
    prices: Dict[str, Dict[str, Dict[str, float]]],
    limit: int = 12,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    seen: set[str] = set()
    sh_cur = sse_shares.get(last_date) or {}
    sh_prv = sse_shares.get(prev_date) or {} if prev_date else {}
    sz_cur = szse_official.get(last_date) or {}
    sz_prv = szse_official.get(prev_date) or {} if prev_date else {}

    for cfg in idx_cfgs:
        idx_name = cfg["name"]
        names = cfg.get("etf_names") or {}
        hnotes = cfg.get("huijin_etf_notes") or {}
        for ex, codes, cur_map, prv_map in (
            ("SH", cfg["sh_etfs"], sh_cur, sh_prv),
            ("SZ", cfg["sz_etfs"], sz_cur, sz_prv),
        ):
            for c in codes:
                if c in seen:
                    continue
                seen.add(c)
                sym = f"{ex.lower()}{c}"
                px = ((prices.get(sym) or {}).get(last_date) or {}).get("close")
                sh_yi = cur_map.get(c)
                if px is None or sh_yi is None:
                    continue
                aum_yi = round(sh_yi * px, 2)
                prv_sh = prv_map.get(c)
                chg_1d_yi = round((sh_yi - prv_sh) * px, 2) if prv_sh is not None else None
                rows.append({
                    "code": c,
                    "name": names.get(c, c),
                    "ex": ex,
                    "index_name": idx_name,
                    "aum_yi": aum_yi,
                    "shares_yi": round(sh_yi, 3),
                    "chg_1d_yi": chg_1d_yi,
                    "close": round(px, 3),
                    "huijin_note": hnotes.get(c, ""),
                })
    rows.sort(key=lambda r: r["aum_yi"], reverse=True)
    return rows[:limit]


def _build_sentinel(
    registry: Dict[str, Any],
    last_date: str,
    prev_date: Optional[str],
    date_5d_ago: Optional[str],
    sse_shares: Dict[str, Dict[str, float]],
    szse_official: Dict[str, Dict[str, float]],
    prices: Dict[str, Dict[str, Dict[str, float]]],
    watch_results: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    """L3 新目标哨兵雷达：过滤行业/主题/跨境，扫描非核心宽基 ETF 异动 + 重点展示中证A500。"""
    # 1) 核心+次级已纳入 10 大指数的 ETF 代码集合
    core_sec_codes: set[str] = set()
    for idx in registry["indices"]:
        if idx.get("include_in_all_a"):
            core_sec_codes.update(idx["sh_etfs"])
            core_sec_codes.update(idx["sz_etfs"])

    # 2) Watch indices (e.g. 中证A500)
    watch_indices: List[Dict[str, Any]] = []
    for idx in registry["indices"]:
        if idx.get("tier") != "watch":
            continue
        res = watch_results.get(idx["id"]) or {}
        ser = res.get("series") or []
        if not ser:
            continue
        latest = _compute_latest_summary(
            ser,
            (res.get("sh_mv_daily") or {}).get(last_date, 0.0),
            (res.get("sz_mv_daily") or {}).get(last_date, 0.0),
            (ser[-1]["idx"] * idx["div_ff"]) if (ser[-1].get("idx") and idx.get("div_ff")) else 0.0,
        )
        sh_tot = (res.get("sh_mv_daily") or {}).get(last_date, 0.0)
        tot = (res.get("total_mv_daily") or {}).get(last_date, 0.0)
        watch_indices.append({
            "id": idx["id"],
            "name": idx["name"],
            "short_name": idx["short_name"],
            "precision_grade": idx["precision_grade"],
            "etf_count": len(idx["sh_etfs"]) + len(idx["sz_etfs"]),
            "aum_yi": latest.get("aum_yi"),
            "pen_pct": latest.get("pen_pct"),
            "chg_1d_pp": latest.get("chg_1d_pp"),
            "chg_5d_pp": latest.get("chg_5d_pp"),
            "sh_share_pct": round(sh_tot / tot * 100.0, 1) if tot > 0 else 0.0,
            "note": (idx.get("huijin_anchor") or {}).get("note", ""),
        })

    # 3) 扫描全市场非核心宽基 ETF 异动（严格过滤 cat == '宽基'，剔除行业主题/跨境）
    anomalies: List[Dict[str, Any]] = []
    if ETF_SNAPSHOT_PATH.is_file():
        try:
            snap = json.loads(ETF_SNAPSHOT_PATH.read_text(encoding="utf-8"))
            sh_cur = sse_shares.get(last_date) or {}
            sh_prv = sse_shares.get(prev_date) or {} if prev_date else {}
            sh_5d = sse_shares.get(date_5d_ago) or {} if date_5d_ago else {}
            sz_cur = szse_official.get(last_date) or {}
            sz_prv = szse_official.get(prev_date) or {} if prev_date else {}

            for r in snap.get("rows") or []:
                if r.get("cat") != "宽基":
                    continue
                full_code = str(r.get("code") or "")
                if len(full_code) != 8:
                    continue
                ex = full_code[:2].upper()
                code = full_code[2:]
                if code in core_sec_codes:
                    continue
                px = float(r.get("close") or 0.0)
                if px <= 0:
                    continue
                if ex == "SH":
                    cur_sh = sh_cur.get(code)
                    prv_sh = sh_prv.get(code)
                    d5_sh = sh_5d.get(code)
                else:
                    cur_sh = sz_cur.get(code)
                    prv_sh = sz_prv.get(code)
                    d5_sh = None
                if cur_sh is None or cur_sh <= 0:
                    continue

                aum_yi = round(cur_sh * px, 2)
                chg_1d_sh = round(cur_sh - prv_sh, 3) if prv_sh is not None else None
                chg_1d_yi = round(chg_1d_sh * px, 2) if chg_1d_sh is not None else None
                chg_5d_yi = round((cur_sh - d5_sh) * px, 2) if d5_sh is not None else None
                vol_ratio = r.get("ratio")
                tail30 = r.get("tail30_ratio")
                amt_yi = float(r.get("amount") or 0.0) / 1e8

                reasons: List[str] = []
                if chg_1d_sh is not None and chg_1d_sh >= 5.0:
                    reasons.append(f"单日净申购+{chg_1d_sh:.2f}亿份")
                if chg_1d_yi is not None and chg_1d_yi >= 15.0:
                    reasons.append(f"单日净流入+{chg_1d_yi:.1f}亿")
                if chg_5d_yi is not None and chg_5d_yi >= 15.0:
                    reasons.append(f"5日净流入+{chg_5d_yi:.1f}亿")
                if vol_ratio is not None and float(vol_ratio) >= 2.0 and amt_yi >= 1.5 and (chg_1d_yi is None or chg_1d_yi >= 0):
                    reasons.append(f"放量{float(vol_ratio):.1f}倍")

                if reasons:
                    anomalies.append({
                        "code": code,
                        "name": r.get("name") or code,
                        "ex": ex,
                        "aum_yi": aum_yi,
                        "shares_yi": round(cur_sh, 3),
                        "chg_1d_shares_yi": chg_1d_sh,
                        "chg_1d_yi": chg_1d_yi,
                        "chg_5d_yi": chg_5d_yi,
                        "vol_ratio": round(float(vol_ratio), 2) if vol_ratio is not None else None,
                        "tail30_ratio": round(float(tail30), 3) if tail30 is not None else None,
                        "reasons": reasons,
                    })
            anomalies.sort(
                key=lambda x: (
                    abs(x["chg_1d_yi"] or 0.0),
                    abs(x["chg_5d_yi"] or 0.0),
                    x["aum_yi"],
                ),
                reverse=True,
            )
            anomalies = anomalies[:15]
        except Exception as exc:  # noqa: BLE001
            print(f"[sentinel] WARN scan failed: {exc}", flush=True)

    return {
        "as_of": last_date,
        "watch_indices": watch_indices,
        "anomalies": anomalies,
        "excluded_indices": registry.get("excluded_indices") or [],
        "governance_notes": registry.get("governance_notes") or [],
    }


def _build_volume_baselines(
    registry: Dict[str, Any],
    calc_dates: List[str],
    prices: Dict[str, Dict[str, Dict[str, float]]],
    window: int = 20,
) -> Dict[str, Any]:
    """为 6 大核心指数 + 观察池（中证A500）生成近 20 日 ETF 成交额基线（供盘中/盘后集中放量异动检测）。"""
    recent_dates = calc_dates[-window:] if len(calc_dates) >= window else list(calc_dates)
    out_indices: List[Dict[str, Any]] = []
    for cfg in registry["indices"]:
        if cfg.get("tier") not in ("core", "watch"):
            continue
        names = cfg.get("etf_names") or {}
        hnotes = cfg.get("huijin_etf_notes") or {}
        etf_rows: List[Dict[str, Any]] = []
        tot_avg20 = 0.0
        for ex, codes in (("SH", cfg["sh_etfs"]), ("SZ", cfg["sz_etfs"])):
            for c in codes:
                sym = f"{ex.lower()}{c}"
                p_map = prices.get(sym) or {}
                amts = [
                    float(p_map[d]["amount"]) / 1e8
                    for d in recent_dates
                    if d in p_map and p_map[d].get("amount") is not None and float(p_map[d]["amount"]) > 0
                ]
                if not amts:
                    continue
                avg20_yi = sum(amts) / len(amts)
                tot_avg20 += avg20_yi
                if avg20_yi >= 0.3:
                    etf_rows.append({
                        "code": c,
                        "ts_code": f"{c}.{ex}",
                        "name": names.get(c, c),
                        "avg20_yi": round(avg20_yi, 2),
                        "huijin_core": c in hnotes,
                    })
        etf_rows.sort(key=lambda r: r["avg20_yi"], reverse=True)
        out_indices.append({
            "id": cfg["id"],
            "short_name": cfg.get("short_name") or cfg["name"],
            "tier": cfg.get("tier"),
            "avg20_yi": round(tot_avg20, 2),
            "etfs": etf_rows[:6],
        })
    return {
        "as_of": recent_dates[-1] if recent_dates else "",
        "window_days": len(recent_dates),
        "indices": out_indices,
    }


def build_artifact(
    start_date: str = DEFAULT_START_DATE,
    end_date: Optional[str] = None,
    force_prices: bool = False,
) -> Dict[str, Any]:
    """全量构建并原子落盘 data/panel_v2/intraday/dragon_penetration_latest.json。"""
    registry = load_registry()
    prices_doc = load_or_fetch_prices(registry, start_date="2023-09-20", end_date=end_date, force=force_prices)
    prices = prices_doc["symbols"]

    hs300_dates = sorted(prices.get("sh000300", {}).keys())
    calc_dates = [d for d in hs300_dates if d >= start_date and (not end_date or d <= end_date)]
    if not calc_dates:
        raise RuntimeError("eltdx sh000300 返回空交易日序列")

    # 限制末端不超过已有/可拉到的最新上交所官档日（不造假当日未放数）
    ensure_sse_cache([Q3_2023_ANCHOR_DATE] + calc_dates, max_workers=5)
    sse_shares = load_sse_cache([Q3_2023_ANCHOR_DATE] + calc_dates)
    calc_dates = [d for d in calc_dates if d in sse_shares]
    if not calc_dates:
        raise RuntimeError("无可用上交所官方份额缓存日期")

    all_dates = [Q3_2023_ANCHOR_DATE] + calc_dates
    ensure_szse_cache(all_dates, max_workers=4)
    szse_official = load_szse_archives()

    last_date = calc_dates[-1]
    prev_date = calc_dates[-2] if len(calc_dates) >= 2 else None
    date_5d_ago = calc_dates[-6] if len(calc_dates) >= 6 else None

    ltsz_map = load_or_fetch_em_ltsz()
    gmbd = load_or_fetch_gmbd(registry)
    l2_159915 = load_or_fetch_cah_l2_159915(calc_dates[0], last_date)

    # 检测全市场沪/深 ETF 单日拆合股
    all_sh_codes = sorted({c for idx in registry["indices"] for c in idx["sh_etfs"]})
    all_sz_codes = sorted({c for idx in registry["indices"] for c in idx["sz_etfs"]})
    split_mults = detect_split_day_price_mults(all_sh_codes, all_dates, sse_shares, prices, prefix="sh")
    sz_split_mults = detect_split_day_price_mults(all_sz_codes, all_dates, szse_official, prices, prefix="sz")
    if split_mults:
        print(f"[split-guard SH] detected {len(split_mults)} split days: {list(split_mults.items())[:6]}", flush=True)
    if sz_split_mults:
        print(f"[split-guard SZ] detected {len(sz_split_mults)} split days: {list(sz_split_mults.items())[:6]}", flush=True)

    # 计算每只注册表指数
    idx_results: Dict[str, Dict[str, Any]] = {}
    idx_by_id: Dict[str, Dict[str, Any]] = {}
    for cfg in registry["indices"]:
        idx_by_id[cfg["id"]] = cfg
        idx_results[cfg["id"]] = _build_index_daily_mv(
            cfg, all_dates, calc_dates, sse_shares, szse_official, prices, gmbd, split_mults, sz_split_mults
        )

    # 构建全A 分母（LTSZ × 0.495，缺失时用 sh880008 日涨幅外推）
    idx_880008 = prices.get("sh880008") or {}
    all_a_denom: Dict[str, float] = {}
    last_known_ltsz = None
    last_known_880008 = None
    for d in calc_dates:
        c8 = (idx_880008.get(d) or {}).get("close")
        if d in ltsz_map and ltsz_map[d] > 0:
            ltsz_val = ltsz_map[d]
            last_known_ltsz = ltsz_val
            if c8 and c8 > 0:
                last_known_880008 = c8
        elif last_known_ltsz and last_known_880008 and c8 and c8 > 0:
            ltsz_val = last_known_ltsz * (c8 / last_known_880008)
        else:
            ltsz_val = last_known_ltsz or 880000.0
        all_a_denom[d] = ltsz_val * ALL_A_FF_RATIO

    # 构建 all_a（10 大龙队宽基严格去重汇总 + 含中证A500广义对照 + 四象限）
    core_sec_cfgs = [c for c in registry["indices"] if c.get("include_in_all_a")]
    watch_cfgs = [c for c in registry["indices"] if c.get("tier") == "watch"]

    # 校验代码无重复
    check_codes: set[str] = set()
    all_a_sh_cnt = 0
    all_a_sz_cnt = 0
    for c in core_sec_cfgs:
        for code in c["sh_etfs"]:
            assert code not in check_codes, f"Duplicate SH ETF in all_a: {code}"
            check_codes.add(code)
            all_a_sh_cnt += 1
        for code in c["sz_etfs"]:
            assert code not in check_codes, f"Duplicate SZ ETF in all_a: {code}"
            check_codes.add(code)
            all_a_sz_cnt += 1

    all_a_series: List[Dict[str, Any]] = []
    all_a_sh_mv: Dict[str, float] = {}
    all_a_sz_mv: Dict[str, float] = {}
    for d in calc_dates:
        sh_sum = sum(idx_results[c["id"]]["sh_mv_daily"].get(d, 0.0) for c in core_sec_cfgs)
        sz_sum = sum(idx_results[c["id"]]["sz_mv_daily"].get(d, 0.0) for c in core_sec_cfgs)
        tot_sum = sh_sum + sz_sum
        watch_sum = sum(idx_results[c["id"]]["total_mv_daily"].get(d, 0.0) for c in watch_cfgs)
        denom = all_a_denom[d]
        c8 = (idx_880008.get(d) or {}).get("close")
        all_a_sh_mv[d] = sh_sum
        all_a_sz_mv[d] = sz_sum
        all_a_series.append({
            "d": d,
            "p": round(tot_sum / denom * 100.0, 4),
            "p_sh": round(sh_sum / denom * 100.0, 4),
            "p_alt": round((tot_sum + watch_sum) / denom * 100.0, 4),
            "aum": round(tot_sum, 2),
            "idx": round(c8, 2) if c8 else None,
            "src": "dual_official" if d in szse_official else "sse_plus_sz_mv_ratio",
            "anchor": False,
        })

    # 四象限风格拆解
    tot_last = all_a_sh_mv[last_date] + all_a_sz_mv[last_date]
    style_breakdown: List[Dict[str, Any]] = []
    for b_key, b_label in STYLE_LABELS:
        b_cfgs = [c for c in core_sec_cfgs if c.get("style_bucket") == b_key]
        aum_cur = sum(idx_results[c["id"]]["total_mv_daily"].get(last_date, 0.0) for c in b_cfgs)
        aum_1d = sum(idx_results[c["id"]]["total_mv_daily"].get(prev_date, 0.0) for c in b_cfgs) if prev_date else None
        aum_5d = sum(idx_results[c["id"]]["total_mv_daily"].get(date_5d_ago, 0.0) for c in b_cfgs) if date_5d_ago else None
        style_breakdown.append({
            "key": b_key,
            "label": b_label,
            "aum_yi": round(aum_cur, 2),
            "share_pct": round(aum_cur / tot_last * 100.0, 2) if tot_last > 0 else 0.0,
            "chg_1d_yi": round(aum_cur - aum_1d, 2) if aum_1d is not None else None,
            "chg_5d_yi": round(aum_cur - aum_5d, 2) if aum_5d is not None else None,
            "indices": [c["short_name"] for c in b_cfgs],
        })

    # 组装 indices 字典（严格按 core_order 7 个视图）
    order: List[str] = list(registry["core_order"])
    indices_out: Dict[str, Any] = {}

    indices_out["all_a"] = {
        "id": "all_a",
        "name": "全A龙队宽基",
        "short_name": "全A",
        "index_code": "880008.SH",
        "precision_grade": "A",
        "precision_note": "10大龙队宽基（6核心+4次级）场内ETF严格去重汇总（沪深双所官档全3年日频）÷ 全A自由流通市值(东财LTSZ×0.495)",
        "div_ff": None,
        "div_adj": None,
        "etf_count": all_a_sh_cnt + all_a_sz_cnt,
        "sh_count": all_a_sh_cnt,
        "sz_count": all_a_sz_cnt,
        "sh_share_pct": round(all_a_sh_mv[last_date] / tot_last * 100.0, 1) if tot_last > 0 else 0.0,
        "alt_label": "含中证A500广义宽基",
        "latest": _compute_latest_summary(all_a_series, all_a_sh_mv[last_date], all_a_sz_mv[last_date], all_a_denom[last_date]),
        "style_breakdown": style_breakdown,
        "series": all_a_series,
        "l2_proxy": None,
        "top_etfs": _build_top_etfs(core_sec_cfgs, last_date, prev_date, sse_shares, szse_official, prices, limit=15),
    }

    for idx_id in order:
        if idx_id == "all_a":
            continue
        cfg = idx_by_id[idx_id]
        res = idx_results[idx_id]
        ser = res["series"]
        sh_last = res["sh_mv_daily"].get(last_date, 0.0)
        sz_last = res["sz_mv_daily"].get(last_date, 0.0)
        tot_last_i = sh_last + sz_last
        idx_last_px = ((prices.get(cfg["tdx_code"]) or {}).get(last_date) or {}).get("close", 0.0)
        denom_last = idx_last_px * cfg["div_ff"] if (idx_last_px and cfg.get("div_ff")) else 0.0

        if idx_id == "000300.SH":
            alt_label = "成分复算分母(Z哥口径)"
        elif cfg["precision_grade"] == "C" or not cfg.get("div_adj") or abs(float(cfg["div_adj"]) - float(cfg.get("div_ff") or 0.0)) < 1e-6:
            alt_label = None
        else:
            alt_label = "调整市值分母"

        indices_out[idx_id] = {
            "id": idx_id,
            "name": cfg["name"],
            "short_name": cfg["short_name"],
            "index_code": cfg["index_code"],
            "precision_grade": cfg["precision_grade"],
            "precision_note": cfg["precision_note"],
            "div_ff": cfg["div_ff"],
            "div_adj": cfg["div_adj"],
            "etf_count": len(cfg["sh_etfs"]) + len(cfg["sz_etfs"]),
            "sh_count": len(cfg["sh_etfs"]),
            "sz_count": len(cfg["sz_etfs"]),
            "sh_share_pct": round(sh_last / tot_last_i * 100.0, 1) if tot_last_i > 0 else 0.0,
            "alt_label": alt_label,
            "latest": _compute_latest_summary(ser, sh_last, sz_last, denom_last),
            "style_breakdown": None,
            "series": ser,
            "l2_proxy": l2_159915 if idx_id == "399006.SZ" else None,
            "top_etfs": _build_top_etfs([cfg], last_date, prev_date, sse_shares, szse_official, prices, limit=12),
        }

    sentinel = _build_sentinel(
        registry, last_date, prev_date, date_5d_ago, sse_shares, szse_official, prices, idx_results
    )
    volume_baselines = _build_volume_baselines(registry, calc_dates, prices, window=20)

    artifact = {
        "ok": True,
        "available": True,
        "schema": 1,
        "meta": {
            "as_of": last_date,
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "range_start": calc_dates[0],
            "range_end": last_date,
            "trading_days": len(calc_dates),
            "share_release_note": "沪深官方份额于交易日盘后约 21:45–22:50 放数，盘中及放数前展示最近官档日定格值",
            "registry_version": registry.get("registry_version", "1.0.0"),
            "holdings_report_anchor": registry.get("holdings_report_anchor", ""),
            "next_audit_window": registry.get("next_audit_window", ""),
            "sim_replay": False,
            "watermark8": "",
        },
        "order": order,
        "indices": indices_out,
        "sentinel": sentinel,
        "volume_baselines": volume_baselines,
        "live": {
            "available": False,
            "asof": "",
            "note": "收盘定格态（盘中由只读接口实时叠加龙头ETF行情）",
            "etfs": [],
        },
    }

    _atomic_write_json(OUT_PATH, artifact)
    sz_kb = OUT_PATH.stat().st_size / 1024.0
    print(f"[DONE] wrote {OUT_PATH} ({sz_kb:.1f} KB, as_of={last_date}, days={len(calc_dates)})", flush=True)
    return artifact


# ---------------------------------------------------------------------------
# 8. --update-today：优先复用 engine/collectors/etf_share_official.py，
#    独立克隆场景自动走纯 stdlib 双所官方兜底（SSE 双锚点硬闸 + SZSE 日期锁）
# ---------------------------------------------------------------------------

def _find_prev_trade_day(target_iso: str, known_dates: Optional[List[str]] = None) -> Optional[str]:
    if known_dates:
        prev = [d for d in known_dates if d < target_iso]
        if prev:
            return prev[-1]
    if CACHE_SSE_DIR.is_dir():
        cached_prev = sorted(p.stem for p in CACHE_SSE_DIR.glob("*.json") if p.stem < target_iso)
        if cached_prev:
            return cached_prev[-1]
    d = dt.date.fromisoformat(target_iso)
    for _ in range(10):
        d -= dt.timedelta(days=1)
        if d.weekday() < 5:
            return d.isoformat()
    return None


def _standalone_build_dual_exchange(
    target_iso: str,
    known_dates: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """纯 stdlib 双交易所官方采集器（无外部仓库依赖）：
    - 上交所：显式 STAT_DATE 双日直拉 + 510300/510050 双锚点防 T-1 副本硬闸门；
    - 深交所：CATALOGID=1945 metadata.subname 日期锁 + zipfile/xml 解析，归档至 OUT_DIR/penetration_cache/szse/。
    """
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
                    raw_prev = (json.loads(p_prev.read_text(encoding="utf-8")).get("tot_vol_wan") or {})
                except Exception:  # noqa: BLE001
                    raw_prev = {}
            if not raw_prev:
                try:
                    raw_prev = fetch_sse_day_raw(prev_iso, max_retries=2)
                except Exception:  # noqa: BLE001
                    raw_prev = {}

        # 双锚点防 T-1 副本硬闸门（510300 + 510050）
        reasons: List[str] = []
        repeats = 0
        present = 0
        for a in SSE_ANCHORS:
            cur = raw_today.get(a)
            prv = raw_prev.get(a)
            if cur is None:
                reasons.append(f"{a} 缺值")
                continue
            present += 1
            if prv is not None and abs(float(cur) - float(prv)) < 1e-6:
                repeats += 1
        if present > 0 and repeats == present:
            reasons.append(f"锚点 {'/'.join(SSE_ANCHORS)} 全部与前一交易日相同（疑似 T-1 副本）")

        if reasons:
            sse_status = {
                "status": "stale_repeat",
                "date": None,
                "prev_date": prev_iso,
                "reason": "；".join(reasons),
            }
        else:
            sse_status = {
                "status": "ok",
                "date": target_iso,
                "prev_date": prev_iso,
                "count": len(raw_today),
            }
            sse_raw_today = raw_today
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        sse_status = {
            "status": "not_released" if "empty_rows" in msg else "error",
            "date": None,
            "prev_date": prev_iso,
            "reason": msg,
        }

    # 深交所官方（优先 scsj_fund_jjgm 带明确 size_date 精确日查，未出数再回退 CATALOGID=1945）
    szse_status: Dict[str, Any] = {"status": "not_released", "date": None, "prev_date": prev_iso}
    existing_sz = load_szse_archives().get(target_iso)
    if existing_sz and len(existing_sz) >= SZSE_HIST_MIN_COUNT:
        szse_status = {"status": "ok", "date": target_iso, "prev_date": prev_iso, "count": len(existing_sz)}
    else:
        hist_hit = False
        try:
            by_date = fetch_szse_hist_range(target_iso, target_iso, max_retries=2)
            day_sh = by_date.get(target_iso)
            if day_sh and len(day_sh) >= SZSE_HIST_MIN_COUNT:
                _save_szse_archive(target_iso, day_sh, CACHE_SZSE_DIR, source="szse.scsj_fund_jjgm")
                szse_status = {"status": "ok", "date": target_iso, "prev_date": prev_iso, "count": len(day_sh)}
                hist_hit = True
        except Exception:  # noqa: BLE001
            hist_hit = False

        if not hist_hit:
            try:
                live_date, live_shares = fetch_szse_latest_standalone(archive_dir=CACHE_SZSE_DIR)
                if live_date == target_iso:
                    szse_status = {"status": "ok", "date": target_iso, "prev_date": prev_iso, "count": len(live_shares)}
                else:
                    szse_status = {
                        "status": "date_mismatch",
                        "date": live_date,
                        "prev_date": prev_iso,
                        "reason": f"深交所官网最新日期为 {live_date} ≠ 目标日 {target_iso}，拒绝跨日采用",
                    }
            except Exception as exc:  # noqa: BLE001
                szse_status = {"status": "error", "date": None, "prev_date": prev_iso, "reason": str(exc)}

    return {
        "date": target_iso,
        "prev_date": prev_iso,
        "exchange_status": {"sse": sse_status, "szse": szse_status},
        "_sse_raw": sse_raw_today,
    }


def _check_dual_exchange(
    target_iso: str,
    all_codes: Tuple[str, ...],
    known_dates: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """优先复用 WS/engine/collectors/etf_share_official.py；缺失时自动走内置纯 stdlib 双所采集器。"""
    eso_file = WS / "engine" / "collectors" / "etf_share_official.py"
    if eso_file.is_file():
        eng_col = str(eso_file.parent)
        if eng_col not in sys.path:
            sys.path.insert(0, eng_col)
        import etf_share_official as eso  # noqa: PLC0415

        rec = eso.build_dual_exchange(
            target_iso,
            all_codes,
            szse_archive_dir=str(SZSE_ARCHIVE_DIR),
            allow_live_szse=True,
        )
        return rec
    return _standalone_build_dual_exchange(target_iso, known_dates=known_dates)


def _read_existing_as_of() -> str:
    if not OUT_PATH.is_file():
        return ""
    try:
        doc = json.loads(OUT_PATH.read_text(encoding="utf-8"))
        return str((doc.get("meta") or {}).get("as_of") or "")
    except Exception:  # noqa: BLE001
        return ""


def run_update_today(
    date_str: Optional[str] = None,
    wait_retry: bool = False,
    retry_interval: int = 600,
    max_retries: int = 4,
) -> int:
    target_iso = _norm_date_iso(date_str) if date_str else dt.date.today().isoformat()
    registry = load_registry()
    all_codes = tuple(
        sorted({c for idx in registry["indices"] for c in (idx["sh_etfs"] + idx["sz_etfs"])})
    )

    # 1) 首次运行自动初始化（尚无产物时先拉齐历史底座）
    prices_refreshed = False
    if not OUT_PATH.is_file():
        print(f"[update-today] {OUT_PATH.name} 尚不存在，自动执行首跑初始化...", flush=True)
        build_artifact(force_prices=True)
        prices_refreshed = True

    # 2) 缺失近期交易日自动补追（如昨晚电脑关机导致中间断档）
    existing_as_of = _read_existing_as_of()
    prices_doc = load_or_fetch_prices(registry, start_date="2023-09-20", force=not prices_refreshed)
    hs300_dates = sorted((prices_doc.get("symbols") or {}).get("sh000300", {}).keys())

    past_trade_days = [d for d in hs300_dates if d >= DEFAULT_START_DATE and d < target_iso]
    missing_past: List[str] = []
    if past_trade_days:
        recent_tail = past_trade_days[-10:]
        for d in past_trade_days:
            need = (existing_as_of and d > existing_as_of) or (d in recent_tail)
            if need and not (CACHE_SSE_DIR / f"{d}.json").is_file():
                missing_past.append(d)

    caught_up = False
    if missing_past:
        print(f"[update-today] 检测到缺失的近期沪市交易日 {missing_past}，自动补追上交所官档...", flush=True)
        res_catch = ensure_sse_cache(missing_past, max_workers=5)
        if res_catch.get("fetched", 0) > 0:
            caught_up = True

    # 3) 检查当日双交易所官档放数（支持 --wait-retry 应对 21:45–22:50 放数窗口）
    total_attempts = (max(0, int(max_retries)) + 1) if wait_retry else 1
    last_sse_st: Dict[str, Any] = {}
    last_szse_st: Dict[str, Any] = {}
    last_sse_raw: Optional[Dict[str, float]] = None

    for attempt in range(total_attempts):
        print(
            f"[update-today] attempt {attempt + 1}/{total_attempts} checking dual-exchange official release "
            f"for {target_iso} ({len(all_codes)} ETFs)...",
            flush=True,
        )
        rec = _check_dual_exchange(target_iso, all_codes, known_dates=hs300_dates)
        last_sse_st = rec["exchange_status"]["sse"]
        last_szse_st = rec["exchange_status"]["szse"]
        if rec.get("_sse_raw"):
            last_sse_raw = rec["_sse_raw"]
        sse_ok = last_sse_st.get("status") == "ok"
        szse_ok = last_szse_st.get("status") == "ok"
        print(
            f"[update-today] SSE={last_sse_st.get('status')} ({last_sse_st.get('date')}), "
            f"SZSE={last_szse_st.get('status')} ({last_szse_st.get('date')})",
            flush=True,
        )

        # 拿齐双所当日官档，或非等待模式且上交所已放数 → 立即落盘退出 0
        if sse_ok and (szse_ok or not wait_retry or attempt == total_attempts - 1):
            raw_sh = last_sse_raw or fetch_sse_day_raw(target_iso, max_retries=3)
            _atomic_write_json(CACHE_SSE_DIR / f"{target_iso}.json", {
                "date": target_iso,
                "source": "sse.commonQuery",
                "unit": "万份 (TOT_VOL, ÷1e4=亿份)",
                "count": len(raw_sh),
                "tot_vol_wan": raw_sh,
            })
            need_price_refresh = target_iso not in hs300_dates
            print(f"[update-today] cached SSE {target_iso} ({len(raw_sh)} ETFs), rebuilding artifact...", flush=True)
            build_artifact(force_prices=need_price_refresh)
            return 0

        if attempt < total_attempts - 1:
            print(
                f"[update-today] {target_iso} 官档未齐（SSE={last_sse_st.get('status')}, "
                f"SZSE={last_szse_st.get('status')}），{retry_interval}s 后第 {attempt + 2}/{total_attempts} 次重试...",
                flush=True,
            )
            time.sleep(max(1, int(retry_interval)))

    if caught_up:
        print("[update-today] 已补追缺失历史交易日，刷新产物（当日尚未放数不造假）...", flush=True)
        build_artifact(force_prices=False)

    print(
        f"[update-today] pending_today: {target_iso} 交易所尚未放数"
        f"（SSE={last_sse_st.get('reason', last_sse_st.get('status'))}, "
        f"SZSE={last_szse_st.get('reason', last_szse_st.get('status'))}），如实保留旧官档不造假，退出 0。",
        flush=True,
    )
    return 0


# ---------------------------------------------------------------------------
# 9. --audit-holdings：批量查询东财 cyrjg 半年报机构占比，打印建议报告（不自动改写注册表）
# ---------------------------------------------------------------------------

def _fetch_cyrjg(code: str) -> Optional[Dict[str, Any]]:
    url = f"https://fundf10.eastmoney.com/FundArchivesDatas.aspx?type=cyrjg&code={code}"
    try:
        req = urllib.request.Request(url, headers=EM_HDR)
        raw = _NO_PROXY_OPENER.open(req, timeout=15).read().decode("utf-8", "ignore")
        for tr in re.findall(r"<tr>(.*?)</tr>", raw, flags=re.S):
            tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)
            if len(tds) >= 5:
                d = re.sub(r"<[^>]+>", "", tds[0]).strip()
                if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
                    return {
                        "report_date": d,
                        "inst_pct": _parse_float(tds[1]),
                        "indiv_pct": _parse_float(tds[2]),
                        "total_shares_yi": _parse_float(tds[4]),
                    }
    except Exception:  # noqa: BLE001
        return None
    return None


def run_audit_holdings() -> int:
    registry = load_registry()
    print("=== 龙队多指数注册表 · 定期报告机构持仓占比审计（只读，不自动改写注册表）===", flush=True)
    print(f"注册表版本: {registry.get('registry_version')} | 当前锚点: {registry.get('holdings_report_anchor')}", flush=True)
    print(f"下次审计窗口: {registry.get('next_audit_window')}\n", flush=True)

    targets: List[Tuple[str, str, str]] = []
    for idx in registry["indices"]:
        # 取每个指数前 2 只核心 ETF 抽检
        sample = (idx["sh_etfs"] + idx["sz_etfs"])[:2]
        for c in sample:
            targets.append((idx["name"], c, (idx.get("etf_names") or {}).get(c, c)))

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(_fetch_cyrjg, c): (idx_nm, c, nm) for idx_nm, c, nm in targets}
        results = []
        for fut in concurrent.futures.as_completed(futs):
            idx_nm, c, nm = futs[fut]
            results.append((idx_nm, c, nm, fut.result()))

    results.sort(key=lambda x: (x[0], x[1]))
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
        return run_update_today(
            args.date,
            wait_retry=args.wait_retry,
            retry_interval=args.retry_interval,
            max_retries=args.max_retries,
        )
    if args.backfill:
        build_artifact(start_date=args.start, end_date=args.end, force_prices=args.force_prices)
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
