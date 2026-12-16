#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PEG 估值选股仪表盘 — 自包含单文件生成器（ELTDX 主通道 + 东财/腾讯/同花顺降级）。"""

import argparse
import csv
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

try:
    import requests as _requests
except ImportError:
    _requests = None
try:
    import httpx as _httpx
except ImportError:
    _httpx = None


class _UrllibResponse:
    def __init__(self, status_code: int, content: bytes):
        self.status_code, self.content = status_code, content

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.text)


class _UrllibSession:
    def __init__(self):
        self.headers: dict[str, str] = {}

    def get(self, url: str, params: dict | None = None, headers: dict | None = None, timeout: int = 20, **_kw):
        full_url = url + (("&" if "?" in url else "?") + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(full_url, headers={**self.headers, **(headers or {})})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return _UrllibResponse(getattr(resp, "status", 200), resp.read())


def _make_http_session():
    if _requests is not None:
        return _requests.Session()
    return _httpx.Client(follow_redirects=True) if _httpx is not None else _UrllibSession()


def _http_get(url: str, params: dict | None = None, headers: dict | None = None, timeout: int = 20):
    if _requests is not None:
        return _requests.get(url, params=params, headers=headers, timeout=timeout)
    if _httpx is not None:
        return _httpx.get(url, params=params, headers=headers, timeout=timeout, follow_redirects=True)
    return _UrllibSession().get(url, params=params, headers=headers, timeout=timeout)


_PEG_DIR = str(Path(__file__).resolve().parent)
if _PEG_DIR not in sys.path:
    sys.path.insert(0, _PEG_DIR)
import bs_fetch as bf
try:
    import eltdx_source as _eltdx_src
except Exception:
    _eltdx_src = None

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
DATACENTER_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
EM_MIN_INTERVAL, THS_MIN_INTERVAL = 0.8, 0.5
CACHE_DIR = os.environ.get("PANEL_PEG_CACHE_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")
SNAPSHOT_CSV = os.path.join(CACHE_DIR, "snapshots.csv")
EXIT_CSV = os.path.join(CACHE_DIR, "exits.csv")

HEALTH: dict[str, dict] = {}
EXCLUDED_COUNTS: dict[str, int] = {}
STRATEGY_PARAMS = {
    "eps_min": 0.1, "roe_min_pct": 3.0, "np_yoy_min_pct": 0.0,
    "mcap_min_yi": 50, "mcap_max_yi": 3000, "pe_max_fallback": 80,
    "quantile_pct": 20, "industry_quota_ratio": 0.08, "industry_quota_min": 4,
    "finance_industry_keywords": ("银行", "保险", "证券", "多元金融", "金融服务", "房地产", "信托"),
}
MARKET_INDICES = {"sh000001": "上证指数", "sz399001": "深证成指", "sz399006": "创业板指", "sh000300": "沪深300"}
EXCLUDE_NAME_PATTERNS = (r"ST", r"退")
EXCLUDE_CODE_PREFIX = ("4", "8", "92", "200", "900")
INDUSTRY_QUOTA_RATIO = STRATEGY_PARAMS["industry_quota_ratio"]
INDUSTRY_QUOTA_MIN = STRATEGY_PARAMS["industry_quota_min"]
UNIVERSE_VERSION = "v2"
REV_MOVE_THR, REV_IND_MIN = 0.005, 3

EXIT_FIELDS = [
    "exit_date", "detect_date", "code", "name", "industry", "reason", "detail", "last_price",
    "px_after_5d", "px_after_10d", "px_after_20d", "ret_after_5d", "ret_after_10d", "ret_after_20d", "priced_at",
]
EXIT_PRICE_COLS = ("px_after_5d", "px_after_10d", "px_after_20d", "ret_after_5d", "ret_after_10d", "ret_after_20d", "priced_at")
SNAPSHOT_FIELDS = [
    "snapshot_date", "snapshot_time", "report_period", "universe_hash", "universe_version", "universe_config", "segment_id",
    "code", "name", "industry", "price", "change_pct", "pe_ttm", "pe_fwd", "g_pct", "cagr_fwd2y_pct",
    "peg", "peg_1y", "peg_cagr", "peg_cons", "rank_spread", "peg_consistent", "ind_pct",
    "eps_cur", "eps_next", "eps_min", "eps_max", "analyst_count", "mcap_yi", "turnover_pct", "pe3y_pct",
    "screen_eps", "screen_np_yoy", "screen_roe", "screen_revenue", "screen_reason", "data_ok",
]
SCORE_LATEST = str(
    (Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_OUT_DIR")
     else (Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() / "panel_v2" if os.environ.get("PANEL_V2_DATA_DIR")
           else Path(__file__).resolve().parents[3] / "data" / "panel_v2")) / "score" / "latest.json"
)

EM_SESSION = _make_http_session()
EM_SESSION.headers.update({"User-Agent": UA})
_em_last_call = [0.0]


def set_cache_dir(path: str) -> None:
    global CACHE_DIR, SNAPSHOT_CSV, EXIT_CSV
    if path:
        CACHE_DIR = os.path.abspath(path)
        SNAPSHOT_CSV = os.path.join(CACHE_DIR, "snapshots.csv")
        EXIT_CSV = os.path.join(CACHE_DIR, "exits.csv")


def data_asof_dt():
    now = datetime.now()
    d = now.date()
    if now.hour * 60 + now.minute < 570:
        d -= timedelta(days=1)
        while d.weekday() >= 5:
            d -= timedelta(days=1)
    return datetime.combine(d, now.time())


def _mkt_prefix(code: str) -> str:
    if code.startswith(("6", "9")):
        return "sh"
    return "bj" if code.startswith(("4", "8", "92")) else "sz"


def _median(vals: list[float]) -> float:
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def _read_csv_map(path: str, key_cols: tuple[str, str]) -> dict[tuple, dict]:
    out: dict[tuple, dict] = {}
    if not os.path.exists(path):
        return out
    try:
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                out[(row.get(key_cols[0]), row.get(key_cols[1]))] = row
    except Exception:
        return {}
    return out


def _write_csv_rows(path: str, fields: list[str], rows: list[dict], sort_key) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in sorted(rows, key=sort_key):
            w.writerow({k: r.get(k, "") for k in fields})


def is_excluded(name: str, code: str) -> bool:
    return not name or not code or code.startswith(EXCLUDE_CODE_PREFIX) or any(re.search(p, name) for p in EXCLUDE_NAME_PATTERNS)


def is_financial_industry(industry: str) -> bool:
    return any(k in (industry or "") for k in STRATEGY_PARAMS["finance_industry_keywords"])


def _health(source: str, ok: bool, n: int = 0, elapsed: float = 0.0):
    h = HEALTH.setdefault(source, {"ok": 0, "fail": 0, "items": 0, "time": 0.0, "status": "—"})
    h["time"] += elapsed
    if ok:
        h["ok"] += 1
        h["items"] = max(h["items"], n)
        h["status"] = "正常"
    else:
        h["fail"] += 1
        h["status"] = "不可用/降级"


def em_get(url: str, params: dict | None = None, headers: dict | None = None, timeout: int = 20, **kw):
    if (wait := EM_MIN_INTERVAL - (time.time() - _em_last_call[0])) > 0:
        time.sleep(wait + random.uniform(0.1, 0.3))
    try:
        return EM_SESSION.get(url, params=params, headers=headers, timeout=timeout, **kw)
    finally:
        _em_last_call[0] = time.time()


def ths_get(url: str, headers: dict | None = None, timeout: int = 20):
    h = {"User-Agent": UA, "Referer": "https://basic.10jqka.com.cn/", **(headers or {})}
    for attempt in range(3):
        try:
            r = _http_get(url, headers=h, timeout=timeout)
            if r.status_code == 200 and len(r.content) > 500:
                return r
        except Exception:
            pass
        time.sleep(1.0 + attempt)
    return None


def tencent_get(url: str, timeout: int = 15):
    time.sleep(0.15)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("gbk", "ignore")
    except Exception:
        return ""


def _quarter_ends(n: int = 8) -> list[str]:
    now = datetime.now()
    q, ends = (now.month - 1) // 3 + 1, []
    for i in range(n):
        qy, qq = now.year, q - i
        while qq <= 0:
            qq += 4
            qy -= 1
        ends.append(f"{qy}-{qq * 3:02d}-{'31' if qq in (1, 4) else '30'}")
    return ends


def _report_short_label(period: str) -> tuple[str, str]:
    try:
        y, m = str(period)[:4], int(str(period)[5:7])
    except (ValueError, TypeError):
        return "", ""
    q = {3: 1, 6: 2, 9: 3, 12: 4}.get(m)
    if not q or not y.isdigit():
        return "", ""
    labels = {1: ("一季报", "一季度累计同比"), 2: ("中报", "半年度累计同比"), 3: ("三季报", "前三季度累计同比"), 4: ("年报", "全年累计同比")}
    return f"{y}{labels[q][0]}", labels[q][1]


def detect_latest_report_period() -> tuple[str, str]:
    labels = {1: "一季报", 2: "中报", 3: "三季报", 4: "年报"}
    cands, counts = _quarter_ends(8), {}
    for stat in cands:
        params = {"reportName": "RPT_LICO_FN_CPD", "columns": "SECURITY_CODE",
                  "filter": f"(REPORTDATE='{stat}')(SECURITY_TYPE=\"A股\")", "pageNumber": "1", "pageSize": "1", "source": "WEB", "client": "WEB"}
        try:
            counts[stat] = (em_get(DATACENTER_URL, params=params, timeout=25).json().get("result") or {}).get("count") or 0
        except Exception:
            counts[stat] = 0
    peak = max(counts.values()) or 1
    chosen = next((s for s in cands if counts[s] >= peak * 0.9), cands[-1])
    q = (int(chosen[5:7]) - 1) // 3 + 1
    return chosen, f"{chosen}（{chosen[:4]}年 {labels[q]}{'' if counts[chosen] > 0 else '·探测失败兜底'}）"


def fetch_em_financial(report_period: str | None = None) -> list[dict]:
    t0 = time.time()
    if report_period is None:
        report_period, _ = detect_latest_report_period()
    rows: list[dict] = []
    for page in range(1, 41):
        params = {
            "reportName": "RPT_LICO_FN_CPD",
            "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,REPORTDATE,BASIC_EPS,TOTAL_OPERATE_INCOME,PARENT_NETPROFIT,WEIGHTAVG_ROE,YSTZ,SJLTZ,BOARD_NAME",
            "filter": f"(REPORTDATE='{report_period}')", "pageNumber": str(page), "pageSize": "500",
            "sortColumns": "SJLTZ", "sortTypes": "-1", "source": "WEB", "client": "WEB",
        }
        try:
            data = (em_get(DATACENTER_URL, params=params, timeout=25).json().get("result") or {}).get("data") or []
        except Exception as e:
            print(f"[WARN] 东财业绩报表第 {page} 页失败: {e}")
            break
        if not data:
            break
        rows.extend(data)
        if len(data) < 500:
            break
    _health("东财业绩报表", bool(rows), len(rows), elapsed=time.time() - t0)
    return rows


def tencent_quote(codes: list[str]) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for i in range(0, len(codes), 60):
        data = tencent_get("https://qt.gtimg.cn/q=" + ",".join(f"{_mkt_prefix(c)}{c}" for c in codes[i:i + 60]))
        for line in data.strip().split(";"):
            if "=" not in line or '"' not in line:
                continue
            vals = line.split('"')[1].split("~")
            if len(vals) < 53:
                continue
            try:
                result[vals[2]] = {
                    "name": vals[1], "price": float(vals[3] or 0), "change_pct": float(vals[32] or 0),
                    "pe_ttm": float(vals[39] or 0), "mcap_yi": float(vals[45] or 0),
                    "pb": float(vals[46] or 0), "turnover_pct": float(vals[38] or 0),
                }
            except ValueError:
                continue
    return result


def sina_hq_quote(codes: list[str]) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for i in range(0, len(codes), 60):
        req = urllib.request.Request("https://hq.sinajs.cn/list=" + ",".join(f"{_mkt_prefix(c)}{c}" for c in codes[i:i + 60]),
                                     headers={"User-Agent": UA, "Referer": "https://finance.sina.com.cn/"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = resp.read().decode("gbk", "ignore")
        except Exception:
            time.sleep(0.2)
            continue
        for line in data.strip().split("\n"):
            m = re.search(r"_(\d{6})=", line)
            if not m or '"' not in line:
                continue
            vals = line.split('"')[1].split(",")
            if len(vals) < 32:
                continue
            try:
                price, prev = float(vals[3]), float(vals[2])
                result[m.group(1)] = {"name": vals[0], "price": price, "change_pct": round((price / prev - 1) * 100, 2) if prev > 0 else 0,
                                      "pe_ttm": None, "pb": None, "mcap_yi": None, "turnover_pct": None}
            except (ValueError, IndexError):
                continue
        time.sleep(0.15)
    return result


def fetch_sina_universe(max_pages: int = 80) -> list[dict]:
    rows: list[dict] = []
    for page in range(1, max_pages + 1):
        url = f"https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?page={page}&num=80&sort=market_cap&asc=0&node=hs_a"
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://finance.sina.com.cn/"})
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8", "ignore"))
        except Exception:
            break
        if not data:
            break
        for r in data:
            code, name = str(r.get("code") or ""), str(r.get("name") or "")
            if not code or not name:
                continue
            try:
                per, mcap, pb = float(r.get("per") or 0), float(r.get("mktcap") or 0), float(r.get("pb") or 0)
            except (TypeError, ValueError):
                continue
            rows.append({
                "code": code, "name": name, "price": float(r.get("trade") or 0), "change_pct": float(r.get("changepercent") or 0),
                "pe_ttm": per if per > 0 else None, "pb": pb if pb > 0 else None,
                "mcap_yi": round(mcap / 10000, 2) if mcap > 0 else None, "turnover_pct": float(r.get("turnoverratio") or 0) or None,
            })
        time.sleep(0.3)
        if len(data) < 80:
            break
    return rows


def save_cache(data: dict) -> str:
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, f"peg_data_{data_asof_dt().strftime('%Y-%m-%d')}.json")
    Path(path).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def load_latest_cache() -> dict | None:
    if not os.path.isdir(CACHE_DIR):
        return None
    files = sorted(f for f in os.listdir(CACHE_DIR) if f.startswith("peg_data_") and f.endswith(".json"))
    if not files:
        return None
    try:
        return json.loads(Path(CACHE_DIR, files[-1]).read_text(encoding="utf-8"))
    except Exception:
        return None


def _snapshot_row(r: dict, date: str, tstr: str, report_period, uhash: str, seg: tuple[str, str, str] | None = None) -> dict:
    g = lambda k: "" if r.get(k) is None else r.get(k)
    uv, uc, sid = seg or ("", "", "")
    row = {
        "snapshot_date": date, "snapshot_time": tstr, "report_period": report_period or "", "universe_hash": uhash,
        "universe_version": uv, "universe_config": uc, "segment_id": sid,
        "code": r.get("code"), "name": r.get("name"), "industry": r.get("industry"),
        "peg_consistent": "" if r.get("peg_consistent") is None else int(bool(r["peg_consistent"])),
        "screen_eps": g("eps_q"), "screen_np_yoy": g("np_yoy_pct"), "screen_roe": g("roe_pct"), "screen_revenue": g("revenue"),
        "screen_reason": f"粗筛通过(EPS {g('eps_q')}/净利同比 {g('np_yoy_pct')}%/ROE {g('roe_pct')}%/营收 {g('revenue')})",
        "data_ok": int(bool(r.get("data_ok"))),
    }
    for k in ("price", "change_pct", "pe_ttm", "pe_fwd", "g_pct", "cagr_fwd2y_pct", "peg", "peg_1y", "peg_cagr", "peg_cons",
              "rank_spread", "ind_pct", "eps_cur", "eps_next", "eps_min", "eps_max", "analyst_count", "mcap_yi", "turnover_pct", "pe3y_pct"):
        row[k] = g(k)
    return row


def universe_config_hash(max_n: int, exclude_financial: bool, quota_ratio: float = INDUSTRY_QUOTA_RATIO, sort_key: str = "revenue_desc") -> str:
    raw = f"max_n={max_n}|excl_fin={int(bool(exclude_financial))}|quota={quota_ratio}|sort={sort_key}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:8]


def make_segment_id(universe_version: str, config_hash: str, report_period: str | None) -> str:
    m = re.search(r"\d{4}-\d{2}-\d{2}", str(report_period or ""))
    return f"{universe_version}-{config_hash}@{m.group(0) if m else (report_period or 'unknown')}"


def resolve_universe_segment(pool: list[dict], meta: dict) -> tuple[str, str, str]:
    excl = meta.get("exclude_financial")
    if excl is None:
        excl = not any(is_financial_industry(r.get("industry")) for r in pool)
        uv, uc = ("v1" if not excl else "v2"), "inferred"
    else:
        uv, uc = UNIVERSE_VERSION, universe_config_hash(int(meta.get("candidate_limit") or len(pool)), bool(excl))
    return uv, uc, make_segment_id(uv, uc, meta.get("report_period"))


def _read_snapshot_table(path: str) -> dict[tuple, dict]:
    return _read_csv_map(path, ("snapshot_date", "code"))


def classify_exit(code: str, snap_row: dict, fin_index: dict[str, dict] | None, seg_change: dict | None = None) -> tuple[str, str]:
    if fin_index and (r := fin_index.get(code)):
        name, ind = str(r.get("SECURITY_NAME_ABBR") or ""), str(r.get("BOARD_NAME") or "未知")
        try:
            eps, sjltz, roe, rev = float(r.get("BASIC_EPS") or 0), float(r.get("SJLTZ") or 0), float(r.get("WEIGHTAVG_ROE") or 0), float(r.get("TOTAL_OPERATE_INCOME") or 0)
        except (TypeError, ValueError):
            return "数据缺失", "财务字段无法解析"
        if re.search(r"ST|退", name): return "ST/退市", f"名称「{name}」含 ST/退"
        if code.startswith(EXCLUDE_CODE_PREFIX): return "板块不符", "北交所或 B 股，规则内排除"
        if eps <= 0.1: return "EPS 不足", f"最新报告期 EPS={eps:.3f} ≤ 0.1"
        if sjltz <= 0: return "净利同比转负", f"归母净利同比 {sjltz:.1f}% ≤ 0"
        if roe <= 3: return "ROE 不足", f"加权 ROE {roe:.1f}% ≤ 3%"
        if is_financial_industry(ind): return "金融地产剔除", f"行业「{ind}」属金融/地产"
        return "营收排名挤出", f"各项指标通过但未入选，营收 {rev / 1e8:.0f} 亿"
    if seg_change:
        if seg_change.get("kind") == "universe":
            ind = str(snap_row.get("industry") or "")
            return ("金融地产剔除", f"行业「{ind}」规则变更后剔除") if is_financial_industry(ind) else ("池子规则变更", seg_change.get("desc", ""))
        if seg_change.get("kind") == "period":
            return "报告期切换", seg_change.get("desc", "")
    def _num(k):
        try: return float(snap_row.get(k))
        except (TypeError, ValueError): return None
    eps, yoy, roe = _num("screen_eps"), _num("screen_np_yoy"), _num("screen_roe")
    if eps is None and yoy is None and roe is None:
        return "数据缺失", "无财务数据、也无历史粗筛指标"
    if (yoy is not None and yoy <= 0) or (eps is not None and eps <= 0.1) or (roe is not None and roe <= 3):
        return "指标已不满足", f"最后在池时已触线（EPS {eps}/净利同比 {yoy}%/ROE {roe}%）"
    if (eps is not None and eps < 0.3) or (yoy is not None and yoy < 5) or (roe is not None and roe < 5):
        return "指标贴边", f"最后在池时指标余量薄（EPS {eps}/净利同比 {yoy}%/ROE {roe}%）"
    return "营收排名挤出", f"最后在池时指标健康（EPS {eps}/净利同比 {yoy}%/ROE {roe}%）"


def detect_seg_change(seg_by_day: dict[str, tuple], prev_date: str, date: str) -> dict | None:
    a, b = seg_by_day.get(prev_date), seg_by_day.get(date)
    if not a or not b:
        return None
    if a[1] != b[1] or a[2] != b[2]:
        return {"kind": "universe", "desc": f"池子规则 {a[1] or '?'}→{b[1] or '?'}（{prev_date}→{date}）"}
    return {"kind": "period", "desc": f"报告期「{a[0]}」→「{b[0]}」"} if a[0] != b[0] else None


def track_exits(existing: dict[tuple, dict], date: str, cur_codes: set[str], fin_rows: list[dict] | None,
                cur_seg: tuple[str, str, str] | None = None, path: str = "") -> list[dict]:
    days = sorted({d for (d, _) in existing if d and d < date})
    if not days:
        return []
    prev_date = days[-1]
    gone = {c for (d, c) in existing if d == prev_date and c} - cur_codes
    if not gone:
        return []
    seg_by_day = {d: (r.get("report_period") or "", r.get("universe_version") or "", r.get("universe_config") or "")
                  for (d, _), r in existing.items() if d}
    if cur_seg:
        seg_by_day[date] = cur_seg
    fin_index = {str(r.get("SECURITY_CODE") or ""): r for r in fin_rows} if fin_rows else None
    seg_change = detect_seg_change(seg_by_day, prev_date, date)
    out = []
    for c in sorted(gone):
        row = existing.get((prev_date, c)) or {}
        reason, detail = classify_exit(c, row, fin_index, seg_change)
        out.append({"exit_date": prev_date, "detect_date": date, "code": c, "name": row.get("name") or "",
                    "industry": row.get("industry") or "", "reason": reason, "detail": detail,
                    "last_price": row.get("price") or "", **dict.fromkeys(EXIT_PRICE_COLS, "")})
    if path:
        _append_exit_rows(out, path)
    return out


def _append_exit_rows(rows: list[dict], path: str) -> None:
    existing = _read_csv_map(path, ("code", "exit_date"))
    for r in rows:
        key = (r.get("code"), r.get("exit_date"))
        old = existing.get(key) or {}
        merged = dict(r)
        for k in EXIT_PRICE_COLS:
            if old.get(k) not in (None, ""):
                merged[k] = old[k]
        existing[key] = merged
    _write_csv_rows(path, EXIT_FIELDS, list(existing.values()), lambda x: (x.get("exit_date") or "", x.get("code") or ""))


def _restore_exit_prices(path: str, kept: dict[tuple, dict]) -> None:
    if not os.path.exists(path):
        return
    rows = list(_read_csv_map(path, ("code", "exit_date")).values())
    seen = set()
    for r in rows:
        k = (r.get("code"), r.get("exit_date"))
        seen.add(k)
        for c in EXIT_PRICE_COLS:
            if (old := kept.get(k) or {}).get(c) not in (None, ""):
                r[c] = old[c]
    rows.extend(old for k, old in kept.items() if k not in seen)
    _write_csv_rows(path, EXIT_FIELDS, rows, lambda x: (x.get("exit_date") or "", x.get("code") or ""))


def rebuild_exits_from_snapshots(path: str = SNAPSHOT_CSV, exit_path: str = EXIT_CSV, fetch_fin: bool = False) -> str:
    existing = _read_snapshot_table(path)
    days = sorted({d for (d, _) in existing if d})
    if len(days) < 2:
        return ""
    kept = _read_csv_map(exit_path, ("code", "exit_date"))
    if os.path.exists(exit_path):
        os.remove(exit_path)
    seg_by_day = {d: (r.get("report_period") or "", r.get("universe_version") or "", r.get("universe_config") or "")
                  for (d, _), r in existing.items() if d}
    fin_by_period: dict[str, list | None] = {}

    def _fin_for(day: str):
        rp = (seg_by_day.get(day) or ("", "", ""))[0]
        key = rp.split("（")[0].strip() if rp else ""
        if key and key not in fin_by_period:
            try:
                fin_by_period[key] = fetch_em_financial(key) or None
            except Exception:
                fin_by_period[key] = None
        return fin_by_period.get(key)

    n = sum(len(track_exits(existing, cur_d, {c for (d, c) in existing if d == cur_d and c},
                            _fin_for(cur_d) if fetch_fin else None, cur_seg=seg_by_day.get(cur_d), path=exit_path))
            for cur_d in days[1:])
    if kept:
        _restore_exit_prices(exit_path, kept)
    return exit_path if n or os.path.exists(exit_path) else ""


def backfill_exit_prices(exit_path: str = EXIT_CSV, limit: int = 0) -> dict:
    if not os.path.exists(exit_path):
        return {"filled": 0, "total": 0}
    with open(exit_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    targets = [r for r in rows if r.get("priced_at") in (None, "")]
    if limit:
        targets = targets[:limit]
    filled = 0
    for r in targets:
        code, exit_date = r.get("code") or "", r.get("exit_date") or ""
        if not code or not exit_date:
            continue
        dates, closes = fetch_qq_kline(("sh" if code.startswith(("6", "9")) else "sz") + code, days=320)
        base_idx = next((i for i in range(len(dates) - 1, -1, -1) if dates[i] <= exit_date), None)
        if base_idx is None or not closes[base_idx]:
            time.sleep(0.2)
            continue
        base = closes[base_idx]
        for h in (5, 10, 20):
            j = base_idx + h
            r[f"px_after_{h}d"] = closes[j] if (j < len(dates) and closes[j]) else ""
            r[f"ret_after_{h}d"] = round(closes[j] / base - 1, 4) if (j < len(dates) and closes[j]) else ""
        if r.get("ret_after_5d") not in ("", None):
            r["priced_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        else:
            try:
                if (datetime.now() - datetime.strptime(exit_date, "%Y-%m-%d")).days > 45:
                    r["priced_at"] = "unavailable"
            except (ValueError, TypeError):
                pass
        filled += 1
        time.sleep(0.2)
    if filled:
        _write_csv_rows(exit_path, EXIT_FIELDS, rows, lambda x: (x.get("exit_date") or "", x.get("code") or ""))
    return {"filled": filled, "total": len(rows)}


def exit_bias_summary(exit_path: str = EXIT_CSV) -> dict:
    if not os.path.exists(exit_path):
        return {"available": False, "reason": "exits.csv 不存在"}
    with open(exit_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return {"available": False, "reason": "尚无出池记录"}
    reasons: dict[str, int] = {}
    for r in rows:
        k = r.get("reason") or "未分类"
        reasons[k] = reasons.get(k, 0) + 1
    out: dict = {"available": True, "n_exits": len(rows), "reasons": reasons}
    for h in (5, 10, 20):
        vals = []
        for r in rows:
            try: vals.append(float(r.get(f"ret_after_{h}d")))
            except (TypeError, ValueError): pass
        out[f"ret_after_{h}d"] = (
            {"n": len(vals), "median_pct": round(_median(vals) * 100, 2), "mean_pct": round(sum(vals) / len(vals) * 100, 2),
             "min_pct": round(min(vals) * 100, 2), "max_pct": round(max(vals) * 100, 2)} if vals else {"n": 0}
        )
    return out


def append_snapshot(data: dict, path: str = SNAPSHOT_CSV, fin_rows: list[dict] | None = None, track_exit: bool = True) -> str:
    pool = data.get("pool") or []
    if not pool:
        return ""
    gen, meta = data.get("generated") or {}, data.get("meta") or {}
    date = gen.get("date") or datetime.now().strftime("%Y-%m-%d")
    tstr = gen.get("time") or datetime.now().strftime("%H:%M:%S")
    rp = meta.get("report_period")
    uhash = hashlib.md5(",".join(sorted(str(r.get("code") or "") for r in pool)).encode("utf-8")).hexdigest()[:10]
    seg = resolve_universe_segment(pool, meta)
    existing = _read_snapshot_table(path)
    if track_exit:
        try:
            track_exits(existing, date, {str(r["code"]) for r in pool if r.get("code")}, fin_rows, cur_seg=(rp or "", seg[0], seg[1]), path=EXIT_CSV)
        except Exception as e:
            print(f"  [WARN] 出池追踪失败: {e}")
    for r in pool:
        if r.get("code"):
            existing[(date, str(r["code"]))] = _snapshot_row(r, date, tstr, rp, uhash, seg)
    _write_csv_rows(path, SNAPSHOT_FIELDS, list(existing.values()), lambda x: (x.get("snapshot_date") or "", x.get("code") or ""))
    return path


def rebuild_snapshots_from_cache(path: str = SNAPSHOT_CSV) -> str:
    if not os.path.isdir(CACHE_DIR):
        return ""
    files = sorted(f for f in os.listdir(CACHE_DIR) if f.startswith("peg_data_") and f.endswith(".json"))
    if not files:
        return ""
    if os.path.exists(path):
        os.remove(path)
    for fn in files:
        try:
            data = json.loads(Path(CACHE_DIR, fn).read_text(encoding="utf-8"))
        except Exception:
            continue
        if (pool := data.get("pool") or []):
            add_peg_metrics(pool)
            add_industry_neutral(pool)
            append_snapshot(data, path, track_exit=False)
    return path


def ths_eps_forecast(code: str) -> dict | None:
    r = ths_get(f"http://basic.10jqka.com.cn/{code}/worth.html")
    if r is None:
        return None
    m = re.search(r"预测年报每股收益.*?</caption>(.*?)</table>", r.content.decode("gbk", "ignore"), re.S)
    if not m:
        return None
    forecast: dict[str, dict] = {}
    for row in re.findall(r"<tr>(.*?)</tr>", m.group(1), re.S):
        cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)
        if len(cells) < 5:
            continue
        try:
            yr, cnt = int(re.sub(r"\D", "", cells[0])), int(re.sub(r"\D", "", cells[1]))
            mn, mean, mx = [float(re.sub(r"[^\d.\-]", "", cells[i])) for i in (2, 3, 4)]
        except ValueError:
            continue
        if mean > 0 and cnt > 0:
            forecast[str(yr)] = {"eps": mean, "eps_min": mn, "eps_max": mx, "count": cnt}
    return forecast or None


def build_candidates(fin_rows: list[dict], max_n: int, exclude_financial: bool = True, quota_ratio: float = INDUSTRY_QUOTA_RATIO) -> list[dict]:
    candidates = []
    for r in fin_rows:
        code, name = str(r.get("SECURITY_CODE") or ""), str(r.get("SECURITY_NAME_ABBR") or "")
        if is_excluded(name, code):
            continue
        try:
            eps, sjltz, roe, rev = float(r.get("BASIC_EPS") or 0), float(r.get("SJLTZ") or 0), float(r.get("WEIGHTAVG_ROE") or 0), float(r.get("TOTAL_OPERATE_INCOME") or 0)
        except (TypeError, ValueError):
            continue
        if eps <= STRATEGY_PARAMS["eps_min"] or sjltz <= STRATEGY_PARAMS["np_yoy_min_pct"] or roe <= STRATEGY_PARAMS["roe_min_pct"]:
            continue
        ind = str(r.get("BOARD_NAME") or "未知")
        if exclude_financial and is_financial_industry(ind):
            continue
        candidates.append({"code": code, "name": name, "industry": ind, "eps_q": eps, "np_yoy_pct": round(sjltz, 1),
                           "rev_yoy_pct": round(float(r.get("YSTZ") or 0), 1), "roe_pct": round(roe, 1), "revenue": rev})
    quota = max(INDUSTRY_QUOTA_MIN, int(max_n * quota_ratio))
    buckets: dict[str, list] = defaultdict(list)
    for c in candidates:
        buckets[c["industry"]].append(c)
    for b in buckets.values():
        b.sort(key=lambda x: x["revenue"], reverse=True)
    ptr, used, picked = defaultdict(int), defaultdict(int), []
    while len(picked) < max_n:
        best_ind = best_c = None
        for ind, b in buckets.items():
            if used[ind] < quota and ptr[ind] < len(b) and (best_c is None or b[ptr[ind]]["revenue"] > best_c["revenue"]):
                best_ind, best_c = ind, b[ptr[ind]]
        if best_c is None:
            break
        ptr[best_ind] += 1
        used[best_ind] += 1
        picked.append(best_c)
    return picked


def build_candidates_fallback(universe: list[dict], max_n: int) -> list[dict]:
    cands = [
        {"code": r["code"], "name": r["name"], "industry": "未知（数据源降级）",
         "eps_q": None, "np_yoy_pct": None, "rev_yoy_pct": None, "roe_pct": None, "sort_key": r["mcap_yi"]}
        for r in universe
        if not is_excluded(str(r.get("name") or ""), str(r.get("code") or ""))
        and r.get("pe_ttm") and 0 < r["pe_ttm"] <= STRATEGY_PARAMS["pe_max_fallback"]
        and r.get("mcap_yi") and STRATEGY_PARAMS["mcap_min_yi"] <= r["mcap_yi"] <= STRATEGY_PARAMS["mcap_max_yi"]
    ]
    cands.sort(key=lambda x: x["sort_key"], reverse=True)
    return cands[:max_n]


def fetch_pe_pct(codes: list[str], current_pe: dict[str, float], lookback_years: int = 3) -> dict[str, float]:
    cache_path = os.path.join(CACHE_DIR, "bt_pe3y.json")
    try:
        cached = json.loads(Path(cache_path).read_text(encoding="utf-8")) if os.path.exists(cache_path) else {}
    except Exception:
        cached = {}
    todo = [c for c in codes if c not in cached]
    if not todo:
        return {k: v for k, v in cached.items() if k in codes}
    try:
        import baostock  # noqa: F401
    except ImportError:
        return {k: v for k, v in cached.items() if k in codes}
    lg = bf.login()
    if lg is None or lg.error_code != "0":
        return {k: v for k, v in cached.items() if k in codes}
    end_dt, start_dt, result, consec_fail = datetime.now().strftime("%Y-%m-%d"), f"{datetime.now().year - lookback_years}-01-01", dict(cached), 0
    for i, code in enumerate(todo, 1):
        rows, ec, _ = bf.query_robust(("sh." if code.startswith(("6", "9")) else "sz.") + code, "date,peTTM", start_dt, end_dt, adjustflag="1")
        vals = []
        for row in rows:
            if len(row) >= 2:
                try:
                    if (pe := float(row[1])) > 0:
                        vals.append(pe)
                except (TypeError, ValueError):
                    pass
        cur = current_pe.get(code)
        if vals and cur and cur > 0:
            result[code], consec_fail = round(sum(1 for v in vals if v < cur) / len(vals) * 100, 1), 0
        elif ec == "0":
            consec_fail = 0
        else:
            consec_fail += 1
            if consec_fail >= 5:
                break
        if i % 40 == 0 or i == len(todo):
            try:
                Path(cache_path).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
    bf.logout()
    try:
        Path(cache_path).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return {k: v for k, v in result.items() if k in codes}


def fetch_idx_quotes() -> list[dict]:
    out = []
    try:
        for line in tencent_get("https://qt.gtimg.cn/q=" + ",".join(MARKET_INDICES)).strip().split(";"):
            if "=" in line and '"' in line and len(vals := line.split('"')[1].split("~")) >= 33:
                out.append({"name": vals[1], "price": float(vals[3]) if vals[3] else None, "chg": float(vals[32]) if vals[32] else None})
    except Exception:
        _health("腾讯指数行情", False, 0)
        return out
    _health("腾讯指数行情", bool(out), len(out))
    return out


def fetch_market_width(codes: list[str]) -> dict:
    stat = {"up": 0, "down": 0, "flat": 0, "strong_up": 0, "strong_dn": 0, "n": 0}
    for i in range(0, len(codes), 200):
        try:
            data = tencent_get("https://qt.gtimg.cn/q=" + ",".join(("sh" if c.startswith(("6", "9")) else "sz") + c for c in codes[i:i + 200]))
            for line in data.strip().split(";"):
                if "=" not in line or '"' not in line or len(vals := line.split('"')[1].split("~")) < 33:
                    continue
                try:
                    chg = float(vals[32])
                except ValueError:
                    continue
                stat["n"] += 1
                if chg > 0.001:
                    stat["up"] += 1
                    stat["strong_up"] += int(chg >= 9.8)
                elif chg < -0.001:
                    stat["down"] += 1
                    stat["strong_dn"] += int(chg <= -9.8)
                else:
                    stat["flat"] += 1
        except Exception:
            continue
    return stat


def _parse_day(s):
    try: return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
    except Exception: return None


def trading_day_gap(a, b) -> int | None:
    da, db = _parse_day(a), _parse_day(b)
    if not da or not db:
        return None
    sign = 1 if db >= da else -1
    if sign < 0:
        da, db = db, da
    n, d = 0, da
    while d < db:
        d += timedelta(days=1)
        n += int(d.weekday() < 5)
    return sign * n


def load_score_snapshot(path: str | None = None) -> dict:
    p = path or SCORE_LATEST
    out = {"ok": False, "path": p, "asof": None, "rows": {}, "cutoffs": [], "labels": [], "universe": None, "weights": {}, "caliber": "", "reason": "", "mtime": None}
    try:
        out["mtime"] = datetime.fromtimestamp(os.stat(p).st_mtime).strftime("%Y-%m-%d %H:%M")
        raw = json.loads(Path(p).read_text(encoding="utf-8"))
    except FileNotFoundError:
        out["reason"] = "打分产物不存在"
        return out
    except Exception as e:
        out["reason"] = f"打分产物无法解析（{type(e).__name__}）"
        return out
    meta, rows = raw.get("meta") or {}, raw.get("rows") or []
    if not isinstance(rows, list) or not rows:
        out["reason"] = "打分产物无 rows"
        return out
    by: dict[str, dict] = {}
    for r in rows:
        if isinstance(r, dict) and len(c := str(r.get("code6") or "").strip()) == 6 and c.isdigit() and r.get("score") is not None:
            try:
                by[c] = {"score": round(float(r["score"]), 1), "grade": str(r["grade"]).strip() if r.get("grade") else None}
            except (TypeError, ValueError):
                pass
    out.update({
        "ok": bool(by), "asof": str(meta.get("asof") or "")[:10] or None, "rows": by,
        "cutoffs": meta.get("grade_cutoffs") or [], "labels": meta.get("grade_labels") or [],
        "universe": (meta.get("coverage") or {}).get("universe"), "weights": meta.get("weights") or {},
        "caliber": str(meta.get("caliber") or ""), "reason": "" if by else "打分产物里没有可用的 code6/score",
    })
    return out


def attach_scores(data: dict, path: str | None = None) -> dict:
    snap = load_score_snapshot(path)
    peg_asof = str((data.get("generated") or {}).get("date") or "")[:10] or None
    gap = trading_day_gap(peg_asof, snap.get("asof")) if (peg_asof and snap.get("asof")) else None
    pool = data.get("pool") or []
    usable = bool(snap.get("ok")) and gap is not None and abs(gap) <= 1
    reason = ("" if usable else snap.get("reason") or ("无法比对 asof" if gap is None else f"打分 asof {snap.get('asof')} 与本期 {peg_asof} 相差 {abs(gap)} 个交易日"))
    hit = 0
    for r in pool:
        item = snap["rows"].get(str(r.get("code") or "").strip()) if usable else None
        r["score_total"] = item["score"] if item else None
        r["score_grade"] = item["grade"] if item else None
        hit += int(bool(item))
    data.setdefault("meta", {})["score"] = {
        "ok": usable, "asof": snap.get("asof"), "peg_asof": peg_asof, "gap_days": gap,
        "cutoffs": snap.get("cutoffs") or [], "labels": snap.get("labels") or [], "universe": snap.get("universe"),
        "weights": snap.get("weights") or {}, "caliber": snap.get("caliber") or "", "path": snap.get("path"),
        "mtime": snap.get("mtime"), "n_pool": len(pool), "n_matched": hit, "reason": reason,
    }
    return data


def fetch_news_top(pool: list[dict], n: int = 10, per: int = 3) -> list[dict]:
    out = []
    for r in pool[:n]:
        if not (name := r.get("name", "")):
            continue
        items = []
        try:
            param = {"uid": "", "keyword": name, "type": ["cmsArticleWebOld"], "client": "web", "clientType": "web", "clientVersion": "curr",
                     "param": {"cmsArticleWebOld": {"searchScope": "default", "sort": "default", "pageIndex": 1, "pageSize": per, "preTag": "", "postTag": ""}}}
            txt = _http_get("https://search-api-web.eastmoney.com/search/jsonp",
                            params={"cb": "x", "param": json.dumps(param, ensure_ascii=False)},
                            headers={"User-Agent": UA, "Referer": "https://so.eastmoney.com/"}, timeout=12).text
            if txt.startswith("x("):
                for a in ((json.loads(txt[2:-1]).get("result") or {}).get("cmsArticleWebOld") or [])[:per]:
                    u = a.get("url", "")
                    items.append({"title": re.sub(r"<[^>]+>", "", a.get("title", "")).strip(), "date": (a.get("date") or "")[:16],
                                  "url": ("https://finance.eastmoney.com" + u) if u.startswith("/") else u})
        except Exception:
            pass
        if items:
            out.append({"code": r["code"], "name": name, "items": items})
        time.sleep(0.6)
    return out


def fetch_notices_top(pool: list[dict], n: int = 10, per: int = 3) -> list[dict]:
    if not (top := pool[:n]):
        return []
    items = []
    try:
        resp = _http_get("https://np-anotice-stock.eastmoney.com/api/security/ann",
                         params={"sr": "-1", "page_size": str(n * per), "page_index": "1", "ann_type": "A",
                                 "client_source": "web", "stock_list": ",".join(r["code"] for r in top)},
                         headers={"User-Agent": UA}, timeout=15)
        for a in ((resp.json().get("data") or {}).get("list") or []):
            code, art = ((a.get("codes") or [{}])[0].get("stock_code")) or "", a.get("art_code") or ""
            items.append({"code": code, "title": a.get("title", ""), "date": (a.get("notice_date") or "")[:10],
                          "url": f"https://data.eastmoney.com/notices/detail/{code}/{art}.html" if art else ""})
    except Exception:
        pass
    return items


def compute_kline_stats(closes: list[float]) -> dict | None:
    if len(closes) < 20:
        return None
    cur = closes[-1]
    chg = lambda nd: (cur / closes[-1 - nd] - 1) * 100 if len(closes) > nd and closes[-1 - nd] else None
    ma = lambda k: sum(closes[-k:]) / k if len(closes) >= k else None
    gains = sum(max(0.0, closes[i] - closes[i - 1]) for i in range(len(closes) - 14, len(closes))) if len(closes) > 14 else None
    losses = sum(max(0.0, closes[i - 1] - closes[i]) for i in range(len(closes) - 14, len(closes))) if len(closes) > 14 else None
    rsi = None if gains is None else (100.0 if (losses == 0 and gains > 0) else (50.0 if losses == 0 else 100 - 100 / (1 + gains / losses)))
    lo, hi, m5, m20, m60 = min(closes), max(closes), ma(5), ma(20), ma(60)
    c20, c60 = chg(20), chg(60)
    return {"chg20": round(c20, 2) if c20 is not None else None, "chg60": round(c60, 2) if c60 is not None else None,
            "pos_pct": round((cur - lo) / (hi - lo) * 100, 1) if hi > lo else 50.0,
            "ma5": round(m5, 2) if m5 else None, "ma20": round(m20, 2) if m20 else None, "ma60": round(m60, 2) if m60 else None,
            "ma_bull": bool(m5 and m20 and m60 and m5 > m20 > m60), "rsi14": round(rsi, 1) if rsi is not None else None}


def fetch_qq_kline(sym: str, days: int = 60) -> tuple[list[str], list[float]]:
    path = f"appstock/app/fqkline/get?param={sym},day,,,{days},qfq"
    for host in (f"https://proxy.finance.qq.com/ifzqgtimg/{path}", f"https://web.ifzq.gtimg.cn/{path}"):
        try:
            resp = _http_get(host, headers={"User-Agent": UA}, timeout=12)
            if resp.status_code != 200:
                continue
            k = ((resp.json().get("data") or {}).get(sym)) or {}
            dates, closes = [], []
            for row in k.get("qfqday") or k.get("day") or []:
                try:
                    closes.append(float(row[2]))
                    dates.append(str(row[0]))
                except (TypeError, ValueError, IndexError):
                    pass
            if dates and len(dates) == len(closes):
                return dates, closes
        except Exception:
            continue
    return [], []


def fetch_kline_batch(pool: list[dict], n: int = 10, days: int = 60) -> dict:
    out = {}
    for r in pool[:n]:
        code = r["code"]
        dates, closes = fetch_qq_kline(("sh" if code.startswith(("6", "9")) else "sz") + code, days=days)
        if len(closes) >= 20 and (st := compute_kline_stats(closes)):
            out[code] = {"name": r["name"], "dates": dates[-60:], "closes": closes[-60:], "stats": st}
        time.sleep(0.15)
    return out


def _fill_peg_fields(rec: dict, price: float, e0, e1, e2, emin, emax) -> None:
    if e0 is None or e0 <= 0:
        return
    rec["eps_cur"] = round(e0, 3)
    rec["eps_min"] = round(emin, 3) if emin else None
    rec["eps_max"] = round(emax, 3) if emax else None
    if price > 0:
        rec["pe_fwd"] = round(price / e0, 2)
    if e1 is not None and e1 > 0:
        g = e1 / e0 - 1.0
        rec["eps_next"], rec["g_pct"] = round(e1, 3), round(g * 100.0, 1)
        if rec["pe_fwd"] and g > 0:
            rec["peg"], rec["data_ok"] = round(rec["pe_fwd"] / (g * 100.0), 2), True
    if e2 is not None and e2 > 0:
        rec["cagr_fwd2y_pct"] = round(((e2 / e0) ** 0.5 - 1.0) * 100.0, 1)


def compute_peg(cands: list[dict], quotes: dict[str, dict]) -> list[dict]:
    t0, ths_ok, out = time.time(), 0, []
    for c in cands:
        code, q = c["code"], quotes.get(c["code"], {})
        price = q.get("price") or 0
        fc = ths_eps_forecast(code)
        ths_ok += int(bool(fc))
        time.sleep(THS_MIN_INTERVAL)
        rec = {**c, "price": price if price > 0 else None, "change_pct": q.get("change_pct"), "pe_ttm": q.get("pe_ttm"),
               "pb": q.get("pb"), "mcap_yi": q.get("mcap_yi"), "turnover_pct": q.get("turnover_pct"),
               "eps_cur": None, "eps_next": None, "eps_min": None, "eps_max": None, "cagr_fwd2y_pct": None,
               "pe_fwd": None, "g_pct": None, "peg": None, "analyst_count": None, "data_ok": False}
        if fc:
            years = sorted(fc)
            cy = next((y for y in years if int(y) >= datetime.now().year - 1), years[-1])
            fc0, fc1, fc2 = fc.get(cy), fc.get(str(int(cy) + 1)), fc.get(str(int(cy) + 2))
            if fc0 and fc0["eps"] > 0:
                rec["analyst_count"] = fc0["count"]
                _fill_peg_fields(rec, price, fc0["eps"], fc1["eps"] if fc1 else None, fc2["eps"] if fc2 else None, fc0.get("eps_min"), fc0.get("eps_max"))
        out.append(rec)
    _health("同花顺一致预期", ths_ok > 0, ths_ok, elapsed=time.time() - t0)
    return out


def compute_peg_from_eltdx(cands: list[dict], quotes: dict[str, dict], eltdx_map: dict[str, dict]) -> list[dict]:
    out = []
    for c in cands:
        q, em = quotes.get(c["code"], {}), eltdx_map.get(c["code"], {})
        price = q.get("price") or 0
        rec = {
            **c, **{k: (em[k] if em.get(k) is not None else c.get(k)) for k in ("eps_q", "roe_pct", "np_yoy_pct", "rev_yoy_pct")},
            "price": price if price > 0 else None, "change_pct": q.get("change_pct"),
            "pe_ttm": em["pe_ttm"] if em.get("pe_ttm") is not None else q.get("pe_ttm"),
            "pb": em["pb"] if em.get("pb") is not None else q.get("pb"),
            "mcap_yi": em["mcap_yi"] if em.get("mcap_yi") is not None else q.get("mcap_yi"),
            "turnover_pct": q.get("turnover_pct"), "pe3y_pct": em.get("pe3y_pct"), "pb_pct": em.get("pb_pct"),
            "eps_cur": None, "eps_next": None, "eps_min": None, "eps_max": None, "cagr_fwd2y_pct": None,
            "pe_fwd": None, "g_pct": None, "peg": None, "analyst_count": em.get("analyst_count"), "data_ok": False,
        }
        _fill_peg_fields(rec, price, em.get("eps_cur"), em.get("eps_next"), em.get("eps_y2"), em.get("eps_min"), em.get("eps_max"))
        out.append(rec)
    return out


def _spearman(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    if n < 5 or len(b) != n:
        return None

    def _rank(v):
        order, r, i = sorted(range(n), key=lambda k: v[k]), [0.0] * n, 0
        while i < n:
            j = i
            while j + 1 < n and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r

    ra, rb = _rank(a), _rank(b)
    ma, mb = sum(ra) / n, sum(rb) / n
    da = sum((x - ma) ** 2 for x in ra) ** 0.5
    db = sum((y - mb) ** 2 for y in rb) ** 0.5
    return sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / (da * db) if da and db else None


def add_peg_metrics(pool: list[dict]) -> dict:
    for r in pool:
        pe_fwd, g, cagr = r.get("pe_fwd"), r.get("g_pct"), r.get("cagr_fwd2y_pct")
        r["peg_1y"] = r.get("peg")
        r["peg_cagr"] = round(pe_fwd / cagr, 2) if (pe_fwd and cagr and cagr > 0) else None
        pos = [v for v in (g, cagr) if v is not None and v > 0]
        r["peg_cons"] = round(pe_fwd / min(pos), 2) if (pe_fwd and pos) else None
        r["rank_spread"] = r["peg_consistent"] = None
    trip = [r for r in pool if r["peg_1y"] and r["peg_cagr"] and r["peg_cons"]]
    n = len(trip)
    meta = {"n_triple": n, "rank_tol": None, "spearman_1y_cagr": None, "spearman_1y_cons": None, "consistent_n": None, "consistent_pct": None}
    if n >= 8:
        for key, tag in (("peg_1y", "_r1"), ("peg_cagr", "_r2"), ("peg_cons", "_r3")):
            for pos, i in enumerate(sorted(range(n), key=lambda k: trip[k][key]), 1):
                trip[i][tag] = pos
        tol = max(3, int(n * 0.15))
        for r in trip:
            sp = max(r["_r1"], r["_r2"], r["_r3"]) - min(r["_r1"], r["_r2"], r["_r3"])
            r["rank_spread"], r["peg_consistent"] = sp, sp <= tol
            for tag in ("_r1", "_r2", "_r3"):
                r.pop(tag, None)
        s1 = _spearman([r["peg_1y"] for r in trip], [r["peg_cagr"] for r in trip])
        s2 = _spearman([r["peg_1y"] for r in trip], [r["peg_cons"] for r in trip])
        ok_n = sum(1 for r in trip if r["peg_consistent"])
        meta.update({"rank_tol": tol, "spearman_1y_cagr": round(s1, 3) if s1 is not None else None,
                     "spearman_1y_cons": round(s2, 3) if s2 is not None else None, "consistent_n": ok_n, "consistent_pct": round(ok_n / n * 100, 1)})
    return meta


def add_quantile_band(pool: list[dict], q: float = 0.20) -> dict:
    pegs = sorted(r["peg"] for r in pool if r.get("peg") is not None)
    if len(pegs) < 10:
        return {"q": q, "threshold": None, "n_valid": len(pegs), "n_selected": 0}
    k = max(1, int(round(len(pegs) * q)))
    return {"q": q, "threshold": round(pegs[k - 1], 3), "n_valid": len(pegs), "n_selected": k}


def add_industry_neutral(pool: list[dict]) -> dict:
    buckets: dict[str, list[float]] = {}
    for r in pool:
        if r.get("peg") is not None:
            buckets.setdefault(r.get("industry") or "未知", []).append(r["peg"])
    for v in buckets.values():
        v.sort()
    for r in pool:
        lst = buckets.get(r.get("industry") or "未知") or []
        r["ind_pct"] = round(sum(1 for x in lst if x < r["peg"]) / len(lst) * 100) if (r.get("peg") is not None and len(lst) >= 3) else None
    valid = [r for r in pool if r.get("peg") is not None]
    neu_ok = [r for r in valid if r.get("ind_pct") is not None]
    k = max(1, int(round(len(valid) * 0.20))) if len(valid) >= 10 else 0
    overlap = None
    if k:
        raw_top = {r["code"] for r in sorted(valid, key=lambda x: x["peg"])[:k]}
        neu_top = {r["code"] for r in sorted(neu_ok, key=lambda x: x["ind_pct"])[:k]}
        hit = len(raw_top & neu_top)
        overlap = {"k": k, "raw_n": len(raw_top), "neutral_n": len(neu_top), "hit_n": hit,
                   "hit_pct": round(hit / len(raw_top) * 100, 1) if raw_top else None,
                   "raw_only": sorted(raw_top - neu_top)[:10], "neutral_only": sorted(neu_top - raw_top)[:10]}
    return {"n_valid": len(valid), "n_neutral": len(neu_ok), "overlap": overlap}


def build_revision_radar(path: str = SNAPSHOT_CSV, lookback: int = 14, move_thr: float = REV_MOVE_THR, top_n: int = 6) -> dict:
    tbl = _read_snapshot_table(path)
    dates = sorted({k[0] for k in tbl if k[0]})
    if len(dates) < 2:
        return {"ok": False, "reason": "快照不足 2 个观测"}
    latest, win_lo = dates[-1], dates[max(0, len(dates) - lookback)]

    def _f(v):
        try:
            f = float(v)
            return f if f == f else None
        except (TypeError, ValueError):
            return None

    rps = [tbl[k].get("report_period") for k in tbl if k[0] == latest and tbl[k].get("report_period")]
    if not rps or len(set(rps)) > 1:
        return {"ok": False, "reason": "最新快照报告期缺失或不一致"}
    latest_rp = rps[0]
    rp_dates = sorted({k[0] for k in tbl if tbl[k].get("report_period") == latest_rp})
    settle_gap = rp_dates[0] if len(rp_dates) > 1 else None
    cand_dates = [d for d in rp_dates if d != settle_gap and d < latest]
    n_settle_moved = 0
    if settle_gap and len(rp_dates) > 1:
        for c in {k[1] for k in tbl if k[0] == latest}:
            ea = _f((tbl.get((settle_gap, c)) or {}).get("eps_cur"))
            eb = _f((tbl.get((rp_dates[1], c)) or {}).get("eps_cur"))
            if ea and eb and ea > 0 and eb > 0 and abs(eb / ea - 1.0) > move_thr:
                n_settle_moved += 1
    recs = []
    for (d, code), row in tbl.items():
        if d != latest or row.get("report_period") != latest_rp or not (eps_now := _f(row.get("eps_cur"))) or eps_now <= 0:
            continue
        base_d = base_eps = None
        for d2 in cand_dates:
            if d2 >= win_lo and (r2 := tbl.get((d2, code))) and r2.get("report_period") == latest_rp and (e2 := _f(r2.get("eps_cur"))) and e2 > 0:
                base_d, base_eps = d2, e2
                break
        if base_eps is not None:
            recs.append({"code": code, "name": row.get("name") or code, "industry": row.get("industry") or "未知",
                         "base_date": base_d, "eps_base": round(base_eps, 4), "eps_now": round(eps_now, 4),
                         "chg_pct": round((eps_now / base_eps - 1.0) * 100, 2), "peg": _f(row.get("peg"))})
    if not recs:
        return {"ok": False, "reason": f"最新快照（{latest}·{latest_rp}）无同报告期可比基准"}

    _cls = lambda v: "up" if v > move_thr else ("down" if v < -move_thr else "flat")
    for r in recs:
        r["cls"] = _cls(r["chg_pct"] / 100.0)
    n = len(recs)
    dist = {"n": n, **{k: sum(1 for r in recs if r["cls"] == k) for k in ("up", "flat", "down")},
            "median_pct": round(_median([r["chg_pct"] for r in recs]), 2), "move_thr_pct": round(move_thr * 100, 2)}
    dist.update({f"{k}_pct": round(dist[k] / n * 100, 1) for k in ("up", "flat", "down")})

    buckets: dict[str, list[float]] = {}
    for r in recs:
        buckets.setdefault(r["industry"], []).append(r["chg_pct"])
    ind_med = {ind: _median(vs) for ind, vs in buckets.items() if len(vs) >= REV_IND_MIN}
    industries = sorted([{"industry": ind, "n": len(buckets[ind]), "median_pct": round(m, 2)} for ind, m in ind_med.items()], key=lambda x: -x["median_pct"])
    for r in recs:
        if (m0 := ind_med.get(r["industry"])) is None:
            r["chg_neutral_pct"] = r["cls_neutral"] = None
        else:
            r["chg_neutral_pct"] = round(r["chg_pct"] - m0, 2)
            r["cls_neutral"] = _cls(r["chg_neutral_pct"] / 100.0)
    neu = [r for r in recs if r["chg_neutral_pct"] is not None]
    nn = len(neu)
    neutral: dict = {"n": nn, "n_insufficient": n - nn, "min_industry_n": REV_IND_MIN,
                     **{k: sum(1 for r in neu if r["cls_neutral"] == k) for k in ("up", "flat", "down")},
                     "masked_up": sum(1 for r in neu if r["cls"] == "up" and r["cls_neutral"] != "up"),
                     "masked_down": sum(1 for r in neu if r["cls"] == "down" and r["cls_neutral"] != "down")}
    if nn:
        neutral.update({f"{k}_pct": round(neutral[k] / nn * 100, 1) for k in ("up", "flat", "down")})
        sub = {"n": nn, **{k: sum(1 for r in neu if r["cls"] == k) for k in ("up", "flat", "down")}}
        sub.update({f"{k}_pct": round(sub[k] / nn * 100, 1) for k in ("up", "flat", "down")})
        neutral["dist_matched"] = sub
    _slim = lambda r: {"code": r["code"], "name": r["name"], "industry": r["industry"], "raw_pct": r["chg_pct"], "neutral_pct": r["chg_neutral_pct"]}
    camo = [r for r in neu if r["cls"] in ("up", "down") and r["cls_neutral"] == "flat"]
    reve = [r for r in neu if r["cls"] == "flat" and r["cls_neutral"] in ("up", "down")]
    neutral.update({"camouflage_n": len(camo), "revealed_n": len(reve),
                    "camouflage_list": [_slim(r) for r in sorted(camo, key=lambda x: -abs(x["chg_pct"]))][:6],
                    "revealed_list": [_slim(r) for r in sorted(reve, key=lambda x: -abs(x["chg_neutral_pct"] or 0))][:6]})
    bds = sorted({r["base_date"] for r in recs})
    return {
        "ok": True, "latest": latest, "report_period": latest_rp,
        "base_date": bds[0] if len(bds) == 1 else f"{bds[0]}~{bds[-1]}", "n_base_dates": len(bds),
        "settle_gap": settle_gap, "n_settle_moved": n_settle_moved, "dist": dist, "industries": industries,
        "ind_top": industries[:5], "ind_bottom": industries[-5:][::-1],
        "up_top": sorted(recs, key=lambda x: -x["chg_pct"])[:top_n],
        "down_top": sorted(recs, key=lambda x: x["chg_pct"])[:top_n],
        "neutral": neutral, "note": "描述性统计，不是交易信号。",
    }


def render_html(data: dict) -> str:
    """渲染自包含单文件 PEG 估值仪表盘 HTML（内嵌 window.__DATA__，零外部依赖）。"""
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    template = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>PEG 估值选股仪表盘 · 低估成长股雷达</title>
<script>
  (function () {
    var m = /[?&]mode=(light|dark)($|[&#])/.exec(location.search);
    document.documentElement.setAttribute("data-mode", m ? m[1] : "dark");
  })();
</script>
<style>
  :root, [data-mode="dark"] {
    --bg: #10151f; --panel: #151d2e; --card: #1b2436; --border: rgba(120,160,220,.2);
    --text: #e7ecf5; --sub: #9db0c9; --up: #ff5b62; --down: #35c97f;
    --accent: #4da3ff; --warn: #ffc857; --muted: #6e7d94;
  }
  [data-mode="light"] {
    --bg: #f4f6fa; --panel: #ffffff; --card: #f8fafd; --border: rgba(30,50,90,.12);
    --text: #1b2433; --sub: #5b6b82; --up: #d93842; --down: #189e5a;
    --accent: #1d6fe6; --warn: #c78300; --muted: #8a97ab;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 18px 20px 36px; background: var(--bg); color: var(--text);
    font: 13px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  }
  .wrap { max-width: 1440px; margin: 0 auto; }
  .header {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 12px; padding: 14px 18px; background: var(--panel); border: 1px solid var(--border);
    border-radius: 10px; margin-bottom: 14px;
  }
  .title { font-size: 18px; font-weight: 700; letter-spacing: .3px; }
  .subtitle { font-size: 12px; color: var(--sub); margin-top: 2px; }
  .controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .btn, .input, .select {
    background: var(--card); color: var(--text); border: 1px solid var(--border);
    border-radius: 6px; padding: 6px 10px; font-size: 12px; outline: none;
  }
  .btn { cursor: pointer; }
  .btn.active { background: var(--accent); color: #fff; border-color: var(--accent); }
  .kpis {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
    gap: 10px; margin-bottom: 14px;
  }
  .kpi {
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
    padding: 12px 14px;
  }
  .kpi-label { font-size: 11px; color: var(--sub); }
  .kpi-val { font-size: 20px; font-weight: 700; margin-top: 4px; font-variant-numeric: tabular-nums; }
  .kpi-sub { font-size: 11px; color: var(--muted); margin-top: 2px; }
  .tabs { display: flex; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; }
  .panel {
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
    padding: 12px 14px; overflow-x: auto;
  }
  table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
  th, td {
    padding: 8px 10px; border-bottom: 1px solid var(--border); text-align: right; white-space: nowrap;
  }
  th:first-child, td:first-child, th:nth-child(2), td:nth-child(2), th:nth-child(3), td:nth-child(3) {
    text-align: left;
  }
  th {
    color: var(--sub); font-weight: 600; font-size: 12px; cursor: pointer; user-select: none;
    position: sticky; top: 0; background: var(--panel);
  }
  tbody tr:hover { background: rgba(77,163,255,.08); }
  .up { color: var(--up); } .down { color: var(--down); } .warn { color: var(--warn); }
  .badge {
    display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 11px;
    border: 1px solid var(--border); background: var(--card);
  }
  .badge.low { color: var(--down); border-color: var(--down); }
  .badge.mid { color: var(--accent); border-color: var(--accent); }
  .badge.high { color: var(--warn); border-color: var(--warn); }
  .empty { text-align: center; padding: 40px 16px; color: var(--sub); }
  .footer {
    margin-top: 14px; font-size: 11px; color: var(--muted);
    display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px;
  }
</style>
</head>
<body>
<div class="wrap">
  <div class="header">
    <div>
      <div class="title">PEG 估值选股仪表盘 · 低估成长股雷达</div>
      <div class="subtitle" id="metaLine">正在加载内嵌快照数据…</div>
    </div>
    <div class="controls">
      <input class="input" id="searchInput" placeholder="搜索代码 / 名称 / 行业" />
      <select class="select" id="indSelect"><option value="">全部行业</option></select>
      <select class="select" id="bandSelect">
        <option value="">全部分档</option>
        <option value="undervalued">低估 (PEG&lt;1)</option>
        <option value="fair">合理 (1≤PEG&lt;1.5)</option>
        <option value="high">偏高 (PEG≥1.5)</option>
      </select>
      <button class="btn" id="themeBtn" type="button">切换浅/深色</button>
    </div>
  </div>
  <div class="kpis" id="kpiRow"></div>
  <div class="tabs" id="tabRow">
    <button class="btn active" data-tab="pool" type="button">低估成长候选池</button>
    <button class="btn" data-tab="radar" type="button">一致预期修正雷达</button>
    <button class="btn" data-tab="health" type="button">数据源与风控元数据</button>
  </div>
  <div class="panel" id="mainPanel"></div>
  <div class="footer">
    <span>PEG = 前向 PE / (一致预期净利复合增速 G × 100)；本页为自包含离线产物，零外部依赖。</span>
    <span id="footerNote"></span>
  </div>
</div>
<script>
window.__DATA__ = __PAYLOAD__;
</script>
<script>
(function () {
  var D = window.__DATA__ || {};
  var pool = Array.isArray(D.pool) ? D.pool.slice() : [];
  var radar = D.revision_radar || {};
  var state = { tab: "pool", q: "", ind: "", band: "", sortKey: "peg", sortAsc: true };

  function esc(v) {
    return String(v == null ? "" : v)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }
  function fmt(v, digits, suffix) {
    if (v == null || v === "" || Number.isNaN(Number(v))) return "—";
    return Number(v).toFixed(digits == null ? 2 : digits) + (suffix || "");
  }
  function median(arr) {
    var xs = arr.filter(function (x) { return typeof x === "number" && Number.isFinite(x); })
      .sort(function (a, b) { return a - b; });
    if (!xs.length) return null;
    var m = Math.floor(xs.length / 2);
    return xs.length % 2 ? xs[m] : (xs[m - 1] + xs[m]) / 2;
  }
  function pegBand(v) {
    if (typeof v !== "number" || !Number.isFinite(v) || v <= 0) return "other";
    if (v < 1.0) return "undervalued";
    if (v < 1.5) return "fair";
    return "high";
  }
  function initHeader() {
    var gen = D.generated || {};
    var meta = D.meta || {};
    var parts = [];
    if (gen.date || gen.time) parts.push("快照时点: " + [gen.date, gen.time].filter(Boolean).join(" "));
    if (meta.report_label) parts.push("财报期: " + meta.report_label);
    if (meta.cache_mode) parts.push("缓存兜底模式 (" + (meta.cache_date || "未知") + ")");
    if (meta.empty_state) parts.push("空态引导壳 · 请点击面板顶栏「刷新数据」生成完整 PEG 雷达");
    document.getElementById("metaLine").textContent = parts.join("  |  ") || "PEG 估值选股离线报告";
    document.getElementById("footerNote").textContent = "候选池共 " + pool.length + " 只";

    var inds = Array.from(new Set(pool.map(function (r) { return r.industry || ""; }).filter(Boolean))).sort();
    var sel = document.getElementById("indSelect");
    inds.forEach(function (ind) {
      var opt = document.createElement("option");
      opt.value = ind; opt.textContent = ind; sel.appendChild(opt);
    });
  }
  function renderKpis() {
    var validPeg = pool.map(function (r) { return r.peg; }).filter(function (v) { return typeof v === "number" && v > 0; });
    var under = validPeg.filter(function (v) { return v < 1.0; }).length;
    var medPeg = median(validPeg);
    var medPe = median(pool.map(function (r) { return r.pe_fwd != null ? r.pe_fwd : r.pe_ttm; }));
    var medG = median(pool.map(function (r) { return r.growth_pct; }));
    var medRoe = median(pool.map(function (r) { return r.roe; }));
    var cards = [
      { label: "候选池标的数", val: String(pool.length), sub: "有效 PEG " + validPeg.length + " 只" },
      { label: "PEG < 1 低估数", val: String(under), sub: "占比 " + (pool.length ? fmt(under * 100 / pool.length, 1, "%") : "—") },
      { label: "中位 PEG", val: fmt(medPeg, 2), sub: "越低代表成长性价比越高" },
      { label: "中位前向 PE", val: fmt(medPe, 1), sub: "现价 / 一致预期 EPS" },
      { label: "中位预期增速 G", val: fmt(medG, 1, "%"), sub: "明年相对今年 EPS 增幅" },
      { label: "中位 ROE", val: fmt(medRoe, 1, "%"), sub: "盈利质量底线参考" }
    ];
    document.getElementById("kpiRow").innerHTML = cards.map(function (c) {
      return '<div class="kpi"><div class="kpi-label">' + esc(c.label) +
        '</div><div class="kpi-val">' + esc(c.val) +
        '</div><div class="kpi-sub">' + esc(c.sub) + '</div></div>';
    }).join("");
  }
  function filteredPool() {
    var q = state.q.trim().toLowerCase();
    return pool.filter(function (r) {
      if (state.ind && r.industry !== state.ind) return false;
      if (state.band && pegBand(r.peg) !== state.band) return false;
      if (q) {
        var hay = [r.code, r.name, r.industry].join(" ").toLowerCase();
        if (hay.indexOf(q) === -1) return false;
      }
      return true;
    }).sort(function (a, b) {
      var av = a[state.sortKey], bv = b[state.sortKey];
      var an = av == null || av === "", bn = bv == null || bv === "";
      if (an && bn) return 0; if (an) return 1; if (bn) return -1;
      if (typeof av === "number" && typeof bv === "number") return state.sortAsc ? av - bv : bv - av;
      return state.sortAsc ? String(av).localeCompare(String(bv)) : String(bv).localeCompare(String(av));
    });
  }
  function renderPool() {
    var rows = filteredPool();
    if (!rows.length) {
      document.getElementById("mainPanel").innerHTML =
        '<div class="empty">当前筛选条件下无 PEG 标的；若为首次启动，请在面板估值页点击「刷新数据」。</div>';
      return;
    }
    var cols = [
      ["code", "代码"], ["name", "名称"], ["industry", "行业"], ["price", "现价"],
      ["chg_pct", "涨跌幅"], ["peg", "PEG"], ["pe_fwd", "前向PE"], ["pe_ttm", "PE(TTM)"],
      ["growth_pct", "预期增速G"], ["roe", "ROE"], ["mv_yi", "市值(亿)"], ["score", "六维分"]
    ];
    var thead = "<thead><tr>" + cols.map(function (c) {
      var mark = state.sortKey === c[0] ? (state.sortAsc ? " ▲" : " ▼") : "";
      return '<th data-sort="' + c[0] + '">' + c[1] + mark + "</th>";
    }).join("") + "</tr></thead>";
    var tbody = "<tbody>" + rows.slice(0, 300).map(function (r) {
      var chgCls = (r.chg_pct || 0) > 0 ? "up" : ((r.chg_pct || 0) < 0 ? "down" : "");
      var band = pegBand(r.peg);
      var bCls = band === "undervalued" ? "low" : (band === "fair" ? "mid" : "high");
      return "<tr>" +
        "<td>" + esc(r.code) + "</td>" +
        "<td>" + esc(r.name) + "</td>" +
        "<td>" + esc(r.industry || "—") + "</td>" +
        "<td>" + fmt(r.price, 2) + "</td>" +
        '<td class="' + chgCls + '">' + fmt(r.chg_pct, 2, "%") + "</td>" +
        '<td><span class="badge ' + bCls + '">' + fmt(r.peg, 2) + "</span></td>" +
        "<td>" + fmt(r.pe_fwd, 1) + "</td>" +
        "<td>" + fmt(r.pe_ttm, 1) + "</td>" +
        "<td>" + fmt(r.growth_pct, 1, "%") + "</td>" +
        "<td>" + fmt(r.roe, 1, "%") + "</td>" +
        "<td>" + fmt(r.mv_yi, 1) + "</td>" +
        "<td>" + fmt(r.score, 1) + "</td>" +
        "</tr>";
    }).join("") + "</tbody>";
    var panel = document.getElementById("mainPanel");
    panel.innerHTML = "<table>" + thead + tbody + "</table>";
    panel.querySelectorAll("th[data-sort]").forEach(function (th) {
      th.onclick = function () {
        var k = th.getAttribute("data-sort");
        state.sortAsc = state.sortKey === k ? !state.sortAsc : (k === "peg" || k === "code");
        state.sortKey = k;
        renderPool();
      };
    });
  }
  function renderRadar() {
    var items = [].concat(radar.upgrades || [], radar.downgrades || [], radar.items || []);
    if (!items.length) {
      document.getElementById("mainPanel").innerHTML =
        '<div class="empty">暂无两期以上历史缓存可供计算盈利预期修正雷达。</div>';
      return;
    }
    var rows = items.slice(0, 120).map(function (it) {
      return "<tr><td>" + esc(it.code) + "</td><td>" + esc(it.name) + "</td><td>" + esc(it.industry || "—") +
        "</td><td>" + fmt(it.eps_rev_pct, 2, "%") + "</td><td>" + fmt(it.peg_now, 2) + "</td><td>" + esc(it.direction || "—") + "</td></tr>";
    }).join("");
    document.getElementById("mainPanel").innerHTML =
      "<table><thead><tr><th>代码</th><th>名称</th><th>行业</th><th>EPS修正</th><th>当前PEG</th><th>方向</th></tr></thead><tbody>" + rows + "</tbody></table>";
  }
  function renderHealth() {
    var h = D.health || {};
    var rows = Object.keys(h).map(function (k) {
      var v = h[k] || {};
      return "<tr><td>" + esc(k) + "</td><td>" + esc(v.status || "—") + "</td><td>" + esc(v.items != null ? v.items : "—") +
        "</td><td>" + esc(v.ok != null ? v.ok : "—") + " / " + esc(v.fail != null ? v.fail : "—") + "</td><td>" + fmt(v.time, 1, "s") + "</td></tr>";
    }).join("");
    document.getElementById("mainPanel").innerHTML = rows
      ? "<table><thead><tr><th>数据源</th><th>状态</th><th>条数</th><th>成功/失败</th><th>耗时</th></tr></thead><tbody>" + rows + "</tbody></table>"
      : '<div class="empty">暂无数据源健康记录。</div>';
  }
  function render() {
    if (state.tab === "pool") renderPool();
    else if (state.tab === "radar") renderRadar();
    else renderHealth();
  }
  document.getElementById("searchInput").oninput = function (e) { state.q = e.target.value; render(); };
  document.getElementById("indSelect").onchange = function (e) { state.ind = e.target.value; render(); };
  document.getElementById("bandSelect").onchange = function (e) { state.band = e.target.value; render(); };
  document.getElementById("themeBtn").onclick = function () {
    var cur = document.documentElement.getAttribute("data-mode") === "light" ? "dark" : "light";
    document.documentElement.setAttribute("data-mode", cur);
  };
  document.getElementById("tabRow").onclick = function (e) {
    var btn = e.target.closest("button[data-tab]");
    if (!btn) return;
    state.tab = btn.getAttribute("data-tab");
    document.querySelectorAll("#tabRow button").forEach(function (b) { b.classList.toggle("active", b === btn); });
    render();
  };
  initHeader();
  renderKpis();
  render();
})();
</script>
</body>
</html>"""
    return template.replace("__PAYLOAD__", payload)


def write_html(html: str, out_path: str) -> None:
    out_p = Path(out_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_p.with_suffix(out_p.suffix + ".tmp")
    tmp.write_text(html, encoding="utf-8")
    os.replace(tmp, out_p)


def write_latest_json(data: dict, out_html_path: str) -> str:
    out_p = Path(out_html_path).resolve().parent / "peg_latest.json"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, out_p)
    return str(out_p)


def print_health(t0: float) -> None:
    print("-" * 60 + "\n数据源健康报告:")
    for name, h in HEALTH.items():
        print(f"  {name:<12} {h['status']:<8} {h['items']:>5} 条 | ok={h['ok']} fail={h['fail']} | {h['time']:.1f}s")
    print(f"总耗时 {time.time() - t0:.0f}s")


def main():
    ap = argparse.ArgumentParser(description="PEG 估值选股仪表盘生成器（自包含单文件）")
    ap.add_argument("--candidates", type=int, default=120)
    ap.add_argument("--out", default="output/peg_dashboard.html")
    ap.add_argument("--skip-fin", action="store_true")
    ap.add_argument("--keep-financials", action="store_true")
    ap.add_argument("--quantile", type=float, default=0.20)
    ap.add_argument("--rebuild-snapshots", action="store_true")
    ap.add_argument("--rebuild-exits", action="store_true")
    ap.add_argument("--with-fin", action="store_true")
    ap.add_argument("--backfill-exit-prices", action="store_true")
    ap.add_argument("--exit-limit", type=int, default=0)
    ap.add_argument("--score", default=None)
    ap.add_argument("--cache-dir", default=None)
    args = ap.parse_args()
    if args.cache_dir:
        set_cache_dir(args.cache_dir)
    if args.rebuild_snapshots:
        p = rebuild_snapshots_from_cache()
        print(f"✓ 快照库已回填: {p}" if p else "!!! 无可用历史缓存")
        rebuild_exits_from_snapshots(fetch_fin=args.with_fin)
        return
    if args.rebuild_exits:
        e = rebuild_exits_from_snapshots(fetch_fin=args.with_fin)
        print(f"✓ 已重建出池记录: {e}" if e else "!!! 快照表不足两期")
        return
    if args.backfill_exit_prices:
        r = backfill_exit_prices(limit=args.exit_limit)
        print(f"✓ 已补出池后价格: {r['filled']}/{r['total']} 只")
        print(json.dumps(exit_bias_summary(), ensure_ascii=False, indent=2))
        return

    t0 = time.time()
    ws_dir = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else Path(__file__).resolve().parents[3]
    use_eltdx = not args.skip_fin and _eltdx_src is not None and _eltdx_src.is_eltdx_available()
    eltdx_endpoints, mode_fin = None, ("eltdx" if use_eltdx else "em")
    fin_rows, universe, finance_map, cands, quotes = [], [], {}, [], {}
    report_period, report_label, market = "", "", {"idx": [], "width": None}
    notices, reports, news = [], [], []

    if use_eltdx:
        try:
            eltdx_endpoints = _eltdx_src.probe_f10_endpoints()
            cands, report_period, report_label, finance_map, f_stats = _eltdx_src.fetch_eltdx_financial_screen(
                ws_dir=ws_dir, max_n=args.candidates, exclude_financial=not args.keep_financials,
                quota_ratio=INDUSTRY_QUOTA_RATIO, quota_min=INDUSTRY_QUOTA_MIN, strategy_params=STRATEGY_PARAMS,
                is_excluded_fn=is_excluded, is_fin_ind_fn=is_financial_industry, endpoints=eltdx_endpoints)
            _health("ELTDX财务与F10摘要", bool(cands), len(cands), elapsed=float(f_stats.get("elapsed") or 0))
            if not cands:
                use_eltdx, mode_fin = False, "em"
        except Exception:
            _health("ELTDX财务与F10摘要", False, 0)
            use_eltdx, mode_fin = False, "em"

    if not use_eltdx:
        report_period, report_label = detect_latest_report_period()
        fin_rows = [] if args.skip_fin else fetch_em_financial(report_period)
        if not fin_rows:
            t_s = time.time()
            universe, mode_fin = fetch_sina_universe(), "sina"
            _health("新浪全市场排行", bool(universe), len(universe), elapsed=time.time() - t_s)
            if not universe:
                if (cached := load_latest_cache()) and cached.get("pool"):
                    cached["meta"] = {**(cached.get("meta") or {}), "cache_mode": True, "cache_date": (cached.get("generated") or {}).get("date", "未知")}
                    attach_scores(cached, args.score)
                    write_html(render_html(cached), args.out)
                    write_latest_json(cached, args.out)
                    print_health(t0)
                    return
                sys.exit(1)
        cands = (build_candidates(fin_rows, args.candidates, exclude_financial=not args.keep_financials)
                 if mode_fin == "em" else build_candidates_fallback(universe, args.candidates))
    if not cands:
        sys.exit(1)
    codes = [c["code"] for c in cands]

    def _drop_suspended(cs, qs):
        tradable = {c["code"]: (qs.get(c["code"], {}).get("turnover_pct") or 0) > 0 for c in cs}
        if sum(tradable.values()) > max(1, len(cs) * 0.5):
            kept = [c for c in cs if tradable.get(c["code"], True)]
            EXCLUDED_COUNTS["suspended"] = len(cs) - len(kept)
            return kept
        EXCLUDED_COUNTS["suspended"] = 0
        return cs

    if use_eltdx:
        t_q = time.time()
        quotes, market = _eltdx_src.fetch_eltdx_quotes_and_market(codes, finance_map)
        _health("ELTDX实时行情", len(quotes) > 0, len(quotes), elapsed=time.time() - t_q)
        w = market.get("width") or {}
        _health("ELTDX市场宽度", bool(w.get("n")), int(w.get("n") or 0))
        EXCLUDED_COUNTS["st_delisted"] = 0
        cands = _drop_suspended(cands, quotes)
        t_c = time.time()
        pool = compute_peg_from_eltdx(cands, quotes, _eltdx_src.fetch_eltdx_consensus_and_valuation([c["code"] for c in cands], endpoints=eltdx_endpoints, report_period=report_period))
        _health("ELTDX一致预期", any(p.get("eps_cur") is not None for p in pool), sum(1 for p in pool if p.get("eps_cur") is not None), elapsed=time.time() - t_c)
        _health("ELTDX估值分位", any(p.get("pe3y_pct") is not None for p in pool), sum(1 for p in pool if p.get("pe3y_pct") is not None))
    else:
        t_ten = time.time()
        quotes = tencent_quote(codes)
        _health("腾讯行情", len(quotes) > 0, len(quotes), elapsed=time.time() - t_ten)
        if len(quotes) < max(1, int(len(codes) * 0.5)):
            t_sq = time.time()
            q2 = sina_hq_quote(codes)
            _health("新浪行情(降级)", len(q2) > 0, len(q2), elapsed=time.time() - t_sq)
            for k, v in q2.items():
                quotes.setdefault(k, v)
        drop_st = [c for c in cands if is_excluded(quotes.get(c["code"], {}).get("name") or c["name"], c["code"])]
        EXCLUDED_COUNTS["st_delisted"] = len(drop_st)
        cands = _drop_suspended([c for c in cands if c not in drop_st], quotes)
        pool = compute_peg(cands, quotes)
        try:
            cur_pe = {p["code"]: p["pe_ttm"] for p in pool if p.get("pe_ttm")}
            pe3y = fetch_pe_pct(list(cur_pe), cur_pe)
            for p in pool:
                p["pe3y_pct"] = pe3y.get(p["code"])
        except Exception:
            for p in pool:
                p["pe3y_pct"] = None

    peg_meta, quant_meta, neutral_meta = add_peg_metrics(pool), add_quantile_band(pool, args.quantile), add_industry_neutral(pool)
    gen = data_asof_dt()
    rp_short, rp_basis = _report_short_label(report_period)
    data = {
        "generated": {"date": gen.strftime("%Y-%m-%d"), "time": gen.strftime("%H:%M:%S"), "weekday": "周" + "一二三四五六日"[gen.weekday()]},
        "meta": {
            "report_period": report_label, "report_period_short": rp_short, "report_basis": rp_basis,
            "sources": (["ELTDX 财务与F10摘要", "ELTDX 实时行情", "ELTDX F10机构一致预期", "ELTDX F10估值分位", "ths_board.db", "ELTDX F10事件"]
                        if use_eltdx else ["东财业绩报表", "腾讯实时行情", "同花顺一致预期", "东财新闻/公告"]),
            "candidate_limit": args.candidates, "exclude_financial": not args.keep_financials,
            "excluded": dict(EXCLUDED_COUNTS), "industry_quota": max(INDUSTRY_QUOTA_MIN, int(args.candidates * INDUSTRY_QUOTA_RATIO)),
            "peg_metrics": peg_meta, "quantile": quant_meta, "neutral": neutral_meta,
            "cache_mode": False, "degraded": mode_fin == "sina", "health": {k: v["status"] for k, v in HEALTH.items()},
        },
        "pool": pool,
    }
    try:
        attach_scores(data, args.score)
    except Exception as e:
        data.setdefault("meta", {})["score"] = {"ok": False, "reason": f"关联异常：{type(e).__name__}"}

    ok_pool = sorted([p for p in pool if p.get("peg") is not None], key=lambda x: x["peg"])
    if use_eltdx:
        try:
            notices, reports, news = _eltdx_src.fetch_eltdx_events_top(ok_pool, ws_dir, n=15, per=3, endpoints=eltdx_endpoints)
            _health("ELTDX公告", bool(notices), len(notices))
            _health("ELTDX研报", bool(reports), len(reports))
            _health("ELTDX新闻", bool(news), sum(len(x["items"]) for x in news))
        except Exception:
            pass
    else:
        try:
            market["idx"] = fetch_idx_quotes()
            all_codes = [c for r in (fin_rows if mode_fin == "em" else universe) if (c := str(r.get("SECURITY_CODE") or r.get("code") or ""))]
            market["width"] = fetch_market_width(all_codes)
            _health("市场宽度统计", bool(market["width"] and market["width"]["n"]), market["width"]["n"])
        except Exception:
            _health("市场宽度统计", False, 0)
        for label, fn in (("个股新闻", lambda: fetch_news_top(ok_pool, 10, 3)), ("个股公告", lambda: fetch_notices_top(ok_pool, 10, 3))):
            try:
                res = fn()
                if label == "个股新闻":
                    news = res
                    _health(label, bool(news), sum(len(x["items"]) for x in news))
                else:
                    notices = res
                    _health(label, bool(notices), len(notices))
            except Exception:
                _health(label, False, 0)

    data["meta"]["health"] = {k: v["status"] for k, v in HEALTH.items()}
    data.update({"market": market, "news": news, "notices": notices, "reports": reports, "klines": {}})
    try:
        append_snapshot(data, fin_rows=fin_rows)
    except Exception as e:
        print(f"  [WARN] 快照写入失败: {e}")
    try:
        data["revision"] = build_revision_radar()
    except Exception as e:
        data["revision"] = {"ok": False, "reason": f"计算异常: {e}"}

    write_html(render_html(data), args.out)
    for fn in (lambda: write_latest_json(data, args.out), lambda: save_cache(data)):
        try:
            fn()
        except Exception as e:
            print(f"  [WARN] 落盘失败: {e}")
    print_health(t0)


if __name__ == "__main__":
    main()
