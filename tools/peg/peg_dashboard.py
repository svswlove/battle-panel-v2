#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PEG 估值选股仪表盘 — 自包含单文件生成器
=========================================
主题：Python 自动算 PEG，找出被低估的成长股

数据管道（全部真实数据源，零 API Key）：
  1. 东财 datacenter 业绩报表  → 全市场财务快照（EPS/净利同比/ROE/行业）
  2. 腾讯财经实时行情          → 候选池 PE(TTM)/PB/市值/涨跌幅（口径校准）
  3. 同花顺机构一致预期        → 今年/明年一致预期 EPS → 前向 PE 与增长率 G

PEG 计算：
  PE_fwd = 现价 / 今年一致预期EPS
  G      = 明年一致预期EPS / 今年一致预期EPS - 1
  PEG    = PE_fwd / (G * 100)
  PEG < 1 视为低估（成长性未充分定价）

输出：单文件 HTML 仪表盘，JSON 通过 <script> 内嵌，零 fetch / 零外部依赖，
      双击即可在浏览器打开（无需服务器）。服务器挂了也不影响查看。

用法：
  python peg_dashboard.py                    # 默认生成 output/peg_dashboard.html
  python peg_dashboard.py --candidates 200   # 调整候选池大小
  python peg_dashboard.py --out my.html      # 自定义输出路径
"""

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
        self.status_code = status_code
        self.content = content

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.text)


class _UrllibSession:
    def __init__(self):
        self.headers: dict[str, str] = {}

    def get(self, url: str, params: dict | None = None, headers: dict | None = None,
            timeout: int = 20, **_kwargs):
        full_url = url
        if params:
            sep = "&" if "?" in url else "?"
            full_url = url + sep + urllib.parse.urlencode(params)
        req_headers = dict(self.headers)
        if headers:
            req_headers.update(headers)
        req = urllib.request.Request(full_url, headers=req_headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return _UrllibResponse(getattr(resp, "status", 200), resp.read())


def _make_http_session():
    if _requests is not None:
        return _requests.Session()
    if _httpx is not None:
        return _httpx.Client(follow_redirects=True)
    return _UrllibSession()


def _http_get(url: str, params: dict | None = None, headers: dict | None = None,
              timeout: int = 20):
    if _requests is not None:
        return _requests.get(url, params=params, headers=headers, timeout=timeout)
    if _httpx is not None:
        return _httpx.get(url, params=params, headers=headers, timeout=timeout, follow_redirects=True)
    return _UrllibSession().get(url, params=params, headers=headers, timeout=timeout)

_PEG_DIR = str(Path(__file__).resolve().parent)
if _PEG_DIR not in sys.path:
    sys.path.insert(0, _PEG_DIR)
import bs_fetch as bf   # baostock 取数的唯一实现（看门狗 + 断流自愈）
try:
    import eltdx_source as _eltdx_src
except Exception:
    _eltdx_src = None

# ─────────────────────────── 配置 ───────────────────────────
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
DATACENTER_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
EM_MIN_INTERVAL = 0.8          # 东财请求最小间隔（秒）——防封铁律
CACHE_DIR = os.environ.get("PANEL_PEG_CACHE_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")


def set_cache_dir(path: str) -> None:
    """运行期覆写缓存与快照目录（便携版指向 data/ 或 夏天-activity/工具/peg/cache 以跨热更新持久化）。"""
    global CACHE_DIR, SNAPSHOT_CSV, EXIT_CSV
    if path:
        CACHE_DIR = os.path.abspath(path)
        SNAPSHOT_CSV = os.path.join(CACHE_DIR, "snapshots.csv")
        EXIT_CSV = os.path.join(CACHE_DIR, "exits.csv")


def data_asof_dt():
    """数据归属时点（2026-11-04 标注）。

    凌晨（09:30 前）跑时，腾讯拿到的是**上一个交易日**的收盘价；此时若把「今天」写进
    generated.date / 缓存文件名，页面会显示一个还没开盘的日期（今晚补跑就出现 11-04）。
    盘后链固定 16:10 后跑，正常就是当天；只有跨零点手动/补跑才需要回退。
    回退跳周末；法定节假日不在日历内（只用它做展示与文件名，不参与计算）。
    """
    now = datetime.now()
    d = now.date()
    if now.hour * 60 + now.minute < 9 * 60 + 30:
        d -= timedelta(days=1)
        while d.weekday() >= 5:
            d -= timedelta(days=1)
    return datetime.combine(d, now.time())

HEALTH: dict[str, dict] = {}   # 数据源健康报告：{源名: {ok, fail, items, time, status}}

# ─────────── 策略参数（主观设定，全部可调；改这里就够，不用翻代码）───────────
# ⚠️ 说明：这些阈值**不是**从数据里优化出来的，是教科书/行业惯例直接取用的。
#    正因为不搜索、不调参，才不存在过拟合；但也意味着它们只是"合理默认"，不是最优。
STRATEGY_PARAMS = {
    "eps_min": 0.1,            # 每股收益下限（元）——排除微利/亏损
    "roe_min_pct": 3.0,        # 加权 ROE 下限（%）——排除低质量盈利
    "np_yoy_min_pct": 0.0,     # 归母净利同比下限（%）——只留正增长
    "mcap_min_yi": 50,         # 降级模式市值下限（亿元）
    "mcap_max_yi": 3000,       # 降级模式市值上限（亿元）
    "pe_max_fallback": 80,     # 降级模式 PE 上限（无财务字段时用它兜底）
    "quantile_pct": 20,        # 低估名单 = PEG 最低的百分之多少
    "industry_quota_ratio": 0.08,
    "industry_quota_min": 4,
    # 金融/地产行业关键词（公开行业分类，非预测）；PEG 对杠杆经营行业适用性有限
    "finance_industry_keywords": ("银行", "保险", "证券", "多元金融",
                                  "金融服务", "房地产", "信托"),
}

# ─────────── 大盘宽基指数（公开交易所注册代码，非测试数据）───────────
# 仪表盘"市场环境"面板展示的宽基指数；腾讯行情接口 代码→名称 映射。
MARKET_INDICES = {
    "sh000001": "上证指数",
    "sz399001": "深证成指",
    "sz399006": "创业板指",
    "sh000300": "沪深300",
}

# ─────────── 排除规则：ST / *ST / 退市整理 / 北交所 / B 股 ───────────
# 为什么按「股票简称」判断：A 股的风险警示与退市整理状态**体现在简称里**
# （ST / *ST / S*ST / SST 前缀，退市整理期加「退」后缀），免费接口不直接给状态位。
# 所以规则集中在这里声明、全项目共用——以前散在 build_candidates 与 fallback 两处，
# 改一处容易漏另一处。
EXCLUDE_NAME_PATTERNS = (r"ST", r"退")     # 简称中出现即排除
EXCLUDE_CODE_PREFIX = ("4", "8", "92",     # 北交所
                       "200", "900")       # B 股（深B / 沪B）

# 被排除的只数（页面披露，保证"筛掉了什么"对粉丝透明）
EXCLUDED_COUNTS: dict[str, int] = {}


def is_excluded(name: str, code: str) -> bool:
    """是否应排除：ST / *ST / 退市整理 / 北交所 / B 股。"""
    if not name or not code:
        return True
    if code.startswith(EXCLUDE_CODE_PREFIX):
        return True
    return any(re.search(p, name) for p in EXCLUDE_NAME_PATTERNS)


def _health(source: str, ok: bool, n: int = 0, elapsed: float = 0.0):
    """记录数据源健康状态（每次运行输出给粉丝看，保证透明）。"""
    h = HEALTH.setdefault(source, {"ok": 0, "fail": 0, "items": 0, "time": 0.0, "status": "—"})
    h["time"] += elapsed
    if ok:
        h["ok"] += 1
        h["items"] = max(h["items"], n)
        h["status"] = "正常"
    else:
        h["fail"] += 1
        h["status"] = "不可用/降级"
THS_MIN_INTERVAL = 0.5         # 同花顺请求最小间隔（秒）

EM_SESSION = _make_http_session()
EM_SESSION.headers.update({"User-Agent": UA})
_em_last_call = [0.0]


def em_get(url: str, params: dict | None = None, headers: dict | None = None,
           timeout: int = 20, **kwargs):
    """东财统一请求入口：串行限流 + 会话复用（防封）。"""
    wait = EM_MIN_INTERVAL - (time.time() - _em_last_call[0])
    if wait > 0:
        time.sleep(wait + random.uniform(0.1, 0.3))
    try:
        return EM_SESSION.get(url, params=params, headers=headers, timeout=timeout, **kwargs)
    finally:
        _em_last_call[0] = time.time()


def ths_get(url: str, headers: dict | None = None, timeout: int = 20):
    """同花顺请求：串行限流 + 重试。"""
    h = {"User-Agent": UA, "Referer": "https://basic.10jqka.com.cn/"}
    if headers:
        h.update(headers)
    for attempt in range(3):
        try:
            r = _http_get(url, headers=h, timeout=timeout)
            if r.status_code == 200 and len(r.content) > 500:
                return r
            time.sleep(1.0 + attempt)
        except Exception:
            time.sleep(1.0 + attempt)
    return None


def tencent_get(url: str, timeout: int = 15):
    """腾讯行情：串行限流。"""
    time.sleep(0.15)
    req = urllib.request.Request(url)
    req.add_header("User-Agent", UA)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("gbk", "ignore")
    except Exception:
        return ""


# ─────────────────────────── 数据拉取 ───────────────────────────

def _quarter_ends(n: int = 8) -> list[str]:
    """过去 n 个季度末报告期（从当前季度往前，最新在前）。公开规则：Q1=3/31, Q2=6/30, Q3=9/30, Q4=12/31。"""
    now = datetime.now()
    q = (now.month - 1) // 3 + 1
    ends = []
    for i in range(n):
        qy, qq = now.year, q - i
        while qq <= 0:
            qq += 4
            qy -= 1
        d = "31" if qq in (1, 4) else "30"
        ends.append(f"{qy}-{qq*3:02d}-{d}")
    return ends


def _report_short_label(period: str) -> tuple[str, str]:
    """把报告期（如 "2026-06-30"）转成 (短标签, 同比口径名)。

    公开规则：季末月 → 报告类型；同比口径名是财务披露的通用说法。
      03-31 → 一季报  / 一季度累计同比
      06-30 → 中报    / 半年度累计同比
      09-30 → 三季报  / 前三季度累计同比
      12-31 → 年报    / 全年累计同比
    无法解析时返回 ("", "")，前端不应显示口径标签（宁可留空也不猜）。
    """
    try:
        y, m = str(period)[:4], int(str(period)[5:7])
    except (ValueError, TypeError):
        return "", ""
    q = {3: 1, 6: 2, 9: 3, 12: 4}.get(m)
    if not q or not y.isdigit():
        return "", ""
    labels = {1: "一季报", 2: "中报", 3: "三季报", 4: "年报"}
    basis = {1: "一季度累计同比", 2: "半年度累计同比",
             3: "前三季度累计同比", 4: "全年累计同比"}
    return f"{y}{labels[q]}", basis[q]


def detect_latest_report_period() -> tuple[str, str]:
    """动态探测「披露充分的最新报告期」：
    1) 查询最近 8 个季度末报告期的披露条数（A股口径）；
    2) 从最新往旧找第一个「披露条数 ≥ 峰值×90%」的报告期——
       中报/年报刚开披露时条数极少（如 8 月初仅百余家），
       用它选股会漏掉大部分公司，因此要求披露充分（接近历史峰值）才采用。
    无接口可用时返回候选最旧一期并标注。"""
    labels = {1: "一季报", 2: "中报", 3: "三季报", 4: "年报"}
    cands = _quarter_ends(8)
    counts = {}
    for stat in cands:
        params = {
            "reportName": "RPT_LICO_FN_CPD",
            "columns": "SECURITY_CODE",
            "filter": f"(REPORTDATE='{stat}')(SECURITY_TYPE=\"A股\")",
            "pageNumber": "1", "pageSize": "1", "source": "WEB", "client": "WEB",
        }
        try:
            d = em_get(DATACENTER_URL, params=params, timeout=25).json()
            counts[stat] = (d.get("result") or {}).get("count") or 0
        except Exception:
            counts[stat] = 0
    peak = max(counts.values()) or 1
    chosen = cands[-1]
    for stat in cands:                       # 最新 → 最旧
        if counts[stat] >= peak * 0.9:       # 披露充分（≥峰值90%）
            chosen = stat
            break
    q = (int(chosen[5:7]) - 1) // 3 + 1
    note = "" if counts[chosen] > 0 else "·探测失败兜底"
    return chosen, f"{chosen}（{chosen[:4]}年 {labels[q]}{note}）"


def fetch_em_financial(report_period: str | None = None) -> list[dict]:
    """东财业绩报表：指定报告期（默认动态探测最新）全市场财务快照（分页拉取，自动限流）。"""
    t_start = time.time()
    if report_period is None:
        report_period, _ = detect_latest_report_period()
    rows: list[dict] = []
    page = 1
    page_size = 500
    while True:
        params = {
            "reportName": "RPT_LICO_FN_CPD",
            "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,REPORTDATE,BASIC_EPS,"
                       "TOTAL_OPERATE_INCOME,PARENT_NETPROFIT,WEIGHTAVG_ROE,"
                       "YSTZ,SJLTZ,BOARD_NAME",
            "filter": f"(REPORTDATE='{report_period}')",
            "pageNumber": str(page),
            "pageSize": str(page_size),
            "sortColumns": "SJLTZ",
            "sortTypes": "-1",
            "source": "WEB",
            "client": "WEB",
        }
        try:
            r = em_get(DATACENTER_URL, params=params, timeout=25)
            d = r.json()
        except Exception as e:
            print(f"[WARN] 东财业绩报表第 {page} 页失败: {e}")
            break
        data = (d.get("result") or {}).get("data") or []
        if not data:
            break
        rows.extend(data)
        print(f"  业绩报表已拉取 {len(rows)} 条 (第 {page} 页)")
        if len(data) < page_size:
            break
        page += 1
        if page > 40:            # 防御：全市场最多约 12 页，40 页兜底
            break
    _health("东财业绩报表", bool(rows), len(rows), elapsed=time.time() - t_start)
    return rows


def tencent_quote(codes: list[str]) -> dict[str, dict]:
    """腾讯批量实时行情（PE/PB/市值/涨跌幅），字段索引为实测口径。"""
    result: dict[str, dict] = {}
    # 分批，每批 60 只
    for i in range(0, len(codes), 60):
        batch = codes[i:i + 60]
        prefixed = []
        for c in batch:
            if c.startswith(("6", "9")):
                prefixed.append(f"sh{c}")
            elif c.startswith(("4", "8", "92")):
                prefixed.append(f"bj{c}")
            else:
                prefixed.append(f"sz{c}")
        url = "https://qt.gtimg.cn/q=" + ",".join(prefixed)
        data = tencent_get(url)
        for line in data.strip().split(";"):
            if "=" not in line or '"' not in line:
                continue
            vals = line.split('"')[1].split("~")
            if len(vals) < 53:
                continue
            code = vals[2]
            try:
                result[code] = {
                    "name": vals[1],
                    "price": float(vals[3]) if vals[3] else 0,
                    "change_pct": float(vals[32]) if vals[32] else 0,
                    "pe_ttm": float(vals[39]) if vals[39] else 0,
                    "mcap_yi": float(vals[45]) if vals[45] else 0,
                    "pb": float(vals[46]) if vals[46] else 0,
                    "turnover_pct": float(vals[38]) if vals[38] else 0,
                }
            except ValueError:
                continue
    return result


def sina_hq_quote(codes: list[str]) -> dict[str, dict]:
    """新浪 hq.sinajs.cn 批量行情（备用：腾讯不可用时降级，仅价格/涨跌幅/成交额）。
    PEG 主逻辑只需价格；PE/PB/市值缺失时页面如实显示「—」。"""
    result: dict[str, dict] = {}
    for i in range(0, len(codes), 60):
        batch = codes[i:i + 60]
        prefixed = []
        for c in batch:
            if c.startswith(("6", "9")):
                prefixed.append(f"sh{c}")
            elif c.startswith(("4", "8", "92")):
                prefixed.append(f"bj{c}")
            else:
                prefixed.append(f"sz{c}")
        url = "https://hq.sinajs.cn/list=" + ",".join(prefixed)
        req = urllib.request.Request(url)
        req.add_header("User-Agent", UA)
        req.add_header("Referer", "https://finance.sina.com.cn/")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = resp.read().decode("gbk", "ignore")
        except Exception:
            time.sleep(0.2)
            continue
        for line in data.strip().split("\n"):
            if "=" not in line or '"' not in line:
                continue
            m = re.search(r"_(\d{6})=", line)
            if not m:
                continue
            code = m.group(1)
            vals = line.split('"')[1].split(",")
            if len(vals) < 32:
                continue
            try:
                price = float(vals[3])
                prev = float(vals[2])
                chg = round((price / prev - 1) * 100, 2) if prev > 0 else 0
                result[code] = {
                    "name": vals[0], "price": price, "change_pct": chg,
                    "pe_ttm": None, "pb": None, "mcap_yi": None, "turnover_pct": None,
                }
            except (ValueError, IndexError):
                continue
        time.sleep(0.15)
    return result


def fetch_sina_universe(max_pages: int = 80) -> list[dict]:
    """新浪全市场排行翻页（备用：东财业绩报表不可用时降级）。
    仅含行情/估值字段（PE/PB/市值/换手率/涨跌幅），无财务字段。"""
    rows: list[dict] = []
    for page in range(1, max_pages + 1):
        url = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
               f"Market_Center.getHQNodeData?page={page}&num=80&sort=market_cap&asc=0&node=hs_a")
        req = urllib.request.Request(url)
        req.add_header("User-Agent", UA)
        req.add_header("Referer", "https://finance.sina.com.cn/")
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                raw = resp.read().decode("utf-8", "ignore")
            data = json.loads(raw)
        except Exception:
            break
        if not data:
            break
        for r in data:
            code = str(r.get("code") or "")
            name = str(r.get("name") or "")
            if not code or not name:
                continue
            try:
                per = float(r.get("per") or 0)
                mktcap_wan = float(r.get("mktcap") or 0)
                pb = float(r.get("pb") or 0)
            except (TypeError, ValueError):
                continue
            rows.append({
                "code": code, "name": name,
                "price": float(r.get("trade") or 0),
                "change_pct": float(r.get("changepercent") or 0),
                "pe_ttm": per if per > 0 else None,     # 新浪 per 为负 = 亏损
                "pb": pb if pb > 0 else None,
                "mcap_yi": round(mktcap_wan / 10000, 2) if mktcap_wan > 0 else None,  # 万元→亿元
                "turnover_pct": float(r.get("turnoverratio") or 0) or None,
            })
        time.sleep(0.3)
        if len(data) < 80:
            break
    return rows


def save_cache(data: dict) -> str:
    """当日数据缓存（接口全挂时兜底用，页面会标注「缓存数据」）。"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, f"peg_data_{data_asof_dt().strftime('%Y-%m-%d')}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return path


def load_latest_cache() -> dict | None:
    """读取最近一次数据缓存，接口全挂时兜底生成页面。"""
    if not os.path.isdir(CACHE_DIR):
        return None
    try:
        files = sorted(f for f in os.listdir(CACHE_DIR)
                       if f.startswith("peg_data_") and f.endswith(".json"))
    except OSError:
        return None
    if not files:
        return None
    try:
        with open(os.path.join(CACHE_DIR, files[-1]), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ─────────────────── point-in-time 快照库 ───────────────────
# 动机：机构一致预期的「历史值」无法从免费接口回溯获取（接口只给当前值）。
# 只有每天把自己的横截面落盘，才能形成可复现的 point-in-time 数据集，
# 供后续信号检验（RankIC / 分组 / 换手）使用。缺失一律留空，不填充。

SNAPSHOT_CSV = os.path.join(CACHE_DIR, "snapshots.csv")
EXIT_CSV = os.path.join(CACHE_DIR, "exits.csv")

# 出池表：记录每只股票「何时、为何」离开候选池，以及离开后的价格走势。
# 存在意义：把幸存者偏差从「一句话」变成「一个可计算的数」。
EXIT_FIELDS = [
    "exit_date", "detect_date", "code", "name", "industry",
    "reason", "detail", "last_price",
    "px_after_5d", "px_after_10d", "px_after_20d",
    "ret_after_5d", "ret_after_10d", "ret_after_20d", "priced_at",
]

SNAPSHOT_FIELDS = [
    "snapshot_date", "snapshot_time", "report_period", "universe_hash",
    "universe_version", "universe_config", "segment_id",
    "code", "name", "industry",
    "price", "change_pct", "pe_ttm", "pe_fwd", "g_pct", "cagr_fwd2y_pct",
    "peg", "peg_1y", "peg_cagr", "peg_cons", "rank_spread", "peg_consistent", "ind_pct",
    "eps_cur", "eps_next", "eps_min", "eps_max", "analyst_count",
    "mcap_yi", "turnover_pct", "pe3y_pct",
    "screen_eps", "screen_np_yoy", "screen_roe", "screen_revenue", "screen_reason",
    "data_ok",
]


def _snapshot_row(r: dict, date: str, tstr: str, report_period, uhash: str,
                  seg: tuple[str, str, str] | None = None) -> dict:
    """单条快照记录。screen_reason 记录当期粗筛指标值，使「当时为何在池子里」可复原。

    seg = (universe_version, universe_config, segment_id)，用于时序分析分段。
    """
    def g(k):
        v = r.get(k)
        return "" if v is None else v

    reason = "粗筛通过(EPS {}/净利同比 {}%/ROE {}%/营收 {})".format(
        g("eps_q"), g("np_yoy_pct"), g("roe_pct"), g("revenue"))
    uv, uc, sid = seg or ("", "", "")
    return {
        "snapshot_date": date, "snapshot_time": tstr,
        "report_period": report_period or "", "universe_hash": uhash,
        "universe_version": uv, "universe_config": uc, "segment_id": sid,
        "code": r.get("code"), "name": r.get("name"), "industry": r.get("industry"),
        "price": g("price"), "change_pct": g("change_pct"), "pe_ttm": g("pe_ttm"),
        "pe_fwd": g("pe_fwd"), "g_pct": g("g_pct"), "cagr_fwd2y_pct": g("cagr_fwd2y_pct"),
        "peg": g("peg"), "peg_1y": g("peg_1y"), "peg_cagr": g("peg_cagr"), "peg_cons": g("peg_cons"),
        "rank_spread": g("rank_spread"),
        "peg_consistent": "" if r.get("peg_consistent") is None else int(bool(r["peg_consistent"])),
        "ind_pct": g("ind_pct"),
        "eps_cur": g("eps_cur"), "eps_next": g("eps_next"), "eps_min": g("eps_min"),
        "eps_max": g("eps_max"), "analyst_count": g("analyst_count"),
        "mcap_yi": g("mcap_yi"), "turnover_pct": g("turnover_pct"), "pe3y_pct": g("pe3y_pct"),
        "screen_eps": g("eps_q"), "screen_np_yoy": g("np_yoy_pct"),
        "screen_roe": g("roe_pct"), "screen_revenue": g("revenue"),
        "screen_reason": reason,
        "data_ok": int(bool(r.get("data_ok"))),
    }


def resolve_universe_segment(pool: list[dict], meta: dict) -> tuple[str, str, str]:
    """解析本期的分段键 (universe_version, universe_config, segment_id)。

    对加字段之前生成的旧缓存（meta 里没有 exclude_financial），
    用池子自身是否含金融行业来**观测推断**，而不是猜测参数：

      池中含金融 → 说明是「营收 top120 含金融」的 v1 规则
      池中不含金融 → 说明是「剔金融 + 行业配额」的 v2 规则

    这是可观测事实，不是假设。
    """
    excl = meta.get("exclude_financial")
    if excl is None:
        excl = not any(is_financial_industry(r.get("industry")) for r in pool)
        uv = "v1" if not excl else "v2"
        uc = "inferred"          # 显式标注：参数由池子内容推断，非原始记录
    else:
        excl = bool(excl)
        uv = UNIVERSE_VERSION
        uc = universe_config_hash(int(meta.get("candidate_limit") or len(pool)), excl)

    sid = make_segment_id(uv, uc, meta.get("report_period"))
    return uv, uc, sid


def _read_snapshot_table(path: str) -> dict[tuple, dict]:
    """读取快照表为 {(date, code): row}。"""
    existing: dict[tuple, dict] = {}
    if not os.path.exists(path):
        return existing
    try:
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                existing[(row.get("snapshot_date"), row.get("code"))] = row
    except Exception as e:
        print(f"  [WARN] 读取快照库失败，将重建: {e}")
        return {}
    return existing


def classify_exit(code: str, snap_row: dict, fin_index: dict[str, dict] | None,
                  seg_change: dict | None = None) -> tuple[str, str]:
    """判断一只股票为何离开候选池。返回 (reason, detail)。

    两级判定，都不猜测：
      1. 当期业绩报表命中 → 用**真实值**精确判定；
      2. 未命中（未披露/接口未返回）→ 用该股**最后在池那期**的粗筛指标做排除法：
         指标余量充足却出池，说明不是基本面恶化，而是排名/规则/口径变化所致。

    seg_change: 本期是否规则/口径变更日。给出 {kind, desc} 时优先按变更归类——
    这类出池与该股自身无关，若混进「基本面恶化」会造成错误的因果解读。
    """
    # ── 一级：真实财务值 ──
    if fin_index:
        r = fin_index.get(code)
        if r:
            name = str(r.get("SECURITY_NAME_ABBR") or "")
            ind = str(r.get("BOARD_NAME") or "未知")
            try:
                eps = float(r.get("BASIC_EPS") or 0)
                sjltz = float(r.get("SJLTZ") or 0)
                roe = float(r.get("WEIGHTAVG_ROE") or 0)
                rev = float(r.get("TOTAL_OPERATE_INCOME") or 0)
            except (TypeError, ValueError):
                return "数据缺失", "财务字段无法解析"
            if re.search(r"ST|退", name):
                return "ST/退市", f"名称「{name}」含 ST/退"
            if code.startswith(("4", "8", "92", "200", "900")):
                return "板块不符", "北交所或 B 股，规则内排除"
            if eps <= 0.1:
                return "EPS 不足", f"最新报告期 EPS={eps:.3f} ≤ 0.1"
            if sjltz <= 0:
                return "净利同比转负", f"归母净利同比 {sjltz:.1f}% ≤ 0"
            if roe <= 3:
                return "ROE 不足", f"加权 ROE {roe:.1f}% ≤ 3%"
            if is_financial_industry(ind):
                return "金融地产剔除", f"行业「{ind}」属金融/地产，规则内剔除"
            return "营收排名挤出", f"各项指标通过但未入选（行业配额/营收排名靠后），营收 {rev / 1e8:.0f} 亿"

    # ── 二级：规则/口径变更（与本股基本面无关）──
    if seg_change:
        ind = str(snap_row.get("industry") or "")
        if seg_change.get("kind") == "universe":
            if is_financial_industry(ind):
                return "金融地产剔除", f"行业「{ind}」在规则变更后不再纳入（{seg_change.get('desc', '')}）"
            return "池子规则变更", seg_change.get("desc", "")

    if seg_change and seg_change.get("kind") == "period":
        return "报告期切换", seg_change.get("desc", "")

    # ── 三级：用最后在池期的指标做排除法 ──
    def num(k):
        try:
            return float(snap_row.get(k))
        except (TypeError, ValueError):
            return None

    eps, yoy, roe = num("screen_eps"), num("screen_np_yoy"), num("screen_roe")
    if eps is None and yoy is None and roe is None:
        return "数据缺失", "无财务数据、也无历史粗筛指标，无法判定"
    if (yoy is not None and yoy <= 0) or (eps is not None and eps <= 0.1) or (roe is not None and roe <= 3):
        return "指标已不满足", f"最后在池时已触线（EPS {eps}/净利同比 {yoy}%/ROE {roe}%）"
    thin = ((eps is not None and eps < 0.3) or (yoy is not None and yoy < 5)
            or (roe is not None and roe < 5))
    if thin:
        return "指标贴边", f"最后在池时指标余量薄（EPS {eps}/净利同比 {yoy}%/ROE {roe}%），下期未过筛"
    return "营收排名挤出", f"最后在池时指标健康（EPS {eps}/净利同比 {yoy}%/ROE {roe}%），非基本面恶化"


def detect_seg_change(seg_by_day: dict[str, tuple], prev_date: str, date: str) -> dict | None:
    """判断两个快照日之间池子规则/报告期是否发生变更。

    这是识别「换手来源」的关键：实测日常相邻期换手中位数 = 0%，
    而报告期切换当天 48%、剔金融上线当天 23% —— 换手全部来自规则变更。

    seg_by_day: {snapshot_date: (report_period, universe_version, universe_config)}
    """
    a, b = seg_by_day.get(prev_date), seg_by_day.get(date)
    if not a or not b:
        return None
    if a[1] != b[1] or a[2] != b[2]:
        return {"kind": "universe",
                "desc": f"池子规则 {a[1] or '?'}→{b[1] or '?'}（{prev_date}→{date}）"}
    if a[0] != b[0]:
        return {"kind": "period", "desc": f"报告期「{a[0]}」→「{b[0]}」"}
    if a[0] == b[0] and a[1] == b[1] and a[2] == b[2]:
        return None
    return None


def track_exits(existing: dict[tuple, dict], date: str, cur_codes: set[str],
                fin_rows: list[dict] | None,
                cur_seg: tuple[str, str, str] | None = None,
                path: str = "") -> list[dict]:
    """对比「上一个快照日」与当期的池子，把消失的股票记入出池表。

    为什么必须记：不记出池原因 → 无法量化幸存者偏差 → 所有回溯收益天然偏乐观。
    实测（2026-09-10，出池表回填完整 + 带财务精确归类后）：
      8/5 起始低估名单 22 只中有 **12 只（55%）** 在 21 天内出池；
      全部 86 条出池中，只有 **12 条（14%）** 是真·基本面恶化（净利同比转负 9 + ROE 不足 3），
      其余 74 条是排名/规则造成（营收排名挤出 45 + 金融地产剔除 29）。
      同窗口对照：出池 58 只 5 日中位 −0.95% vs 留池 62 只 −0.40% → **偏乐观约 0.54 pct**。
    若只看留池样本，这些换手会被完全忽略。
    """
    days = sorted({d for (d, _) in existing if d and d < date})
    if not days:
        return []
    prev_date = days[-1]
    prev_codes = {c for (d, c) in existing if d == prev_date and c}
    gone = prev_codes - cur_codes
    if not gone:
        return []

    seg_by_day: dict[str, tuple] = {}
    for (d, _), r in existing.items():
        if d and d not in seg_by_day:
            seg_by_day[d] = (r.get("report_period") or "",
                             r.get("universe_version") or "",
                             r.get("universe_config") or "")
    if cur_seg:
        seg_by_day[date] = cur_seg

    fin_index = None
    if fin_rows:
        fin_index = {str(r.get("SECURITY_CODE") or ""): r for r in fin_rows}
    seg_change = detect_seg_change(seg_by_day, prev_date, date)

    out = []
    for c in sorted(gone):
        row = existing.get((prev_date, c)) or {}
        reason, detail = classify_exit(c, row, fin_index, seg_change)
        out.append({
            "exit_date": prev_date, "detect_date": date,
            "code": c, "name": row.get("name") or "", "industry": row.get("industry") or "",
            "reason": reason, "detail": detail,
            "last_price": row.get("price") or "",
            "px_after_5d": "", "px_after_10d": "", "px_after_20d": "",
            "ret_after_5d": "", "ret_after_10d": "", "ret_after_20d": "",
            "priced_at": "",
        })
    if path:
        _append_exit_rows(out, path)
    return out


def _append_exit_rows(rows: list[dict], path: str) -> None:
    """把出池记录写入 exits.csv（同 (code, exit_date) 幂等覆盖）。"""
    existing: dict[tuple, dict] = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    existing[(row.get("code"), row.get("exit_date"))] = row
        except Exception:
            existing = {}
    for r in rows:
        key = (r.get("code"), r.get("exit_date"))
        old = existing.get(key) or {}
        # 已补过的价格不因重新判定原因而丢失
        merged = dict(r)
        for k in ("px_after_5d", "px_after_10d", "px_after_20d",
                  "ret_after_5d", "ret_after_10d", "ret_after_20d", "priced_at"):
            if old.get(k) not in (None, ""):
                merged[k] = old[k]
        existing[key] = merged
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=EXIT_FIELDS, extrasaction="ignore")
        w.writeheader()
        for row in sorted(existing.values(), key=lambda x: (x.get("exit_date") or "", x.get("code") or "")):
            w.writerow({k: row.get(k, "") for k in EXIT_FIELDS})


def rebuild_exits_from_snapshots(path: str = SNAPSHOT_CSV,
                                 exit_path: str = EXIT_CSV,
                                 fetch_fin: bool = False) -> str:
    """仅用快照表重建出池记录。

    用途：把加字段之前的出池历史一次性补出来。
    出池判定完全依赖快照表自身的字段（池子成员变化 + 分段键 + 粗筛指标余量），
    因此历史结果是可复现的，不依赖「当时有没有抓到财务数据」。

    fetch_fin=True 时会**按报告期联网补一份财务快照**（每个报告期一次请求），
    让 classify_exit 走「一级判定」——用真实 EPS / 净利同比 / ROE 说明出池原因。
    不开这个开关时，报告期切换造成的出池只能笼统记成「报告期切换」，
    看不出究竟是哪项指标没过筛（信息量差别很大，但多花几次网络请求）。
    """
    existing = _read_snapshot_table(path)
    days = sorted({d for (d, _) in existing if d})
    if len(days) < 2:
        return ""
    # ⚠️ 重建会重写整张表，但「出池后价格」是联网一只只拉回来的、很贵。
    #    先把旧表的这些列存下来，重建完再贴回去，否则每次重建都会把已补好的价格清空。
    kept: dict[tuple, dict] = {}
    if os.path.exists(exit_path):
        try:
            with open(exit_path, encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    kept[(row.get("code"), row.get("exit_date"))] = row
        except Exception:
            kept = {}
        os.remove(exit_path)

    seg_by_day: dict[str, tuple] = {}
    for (d, _), r in existing.items():
        if d and d not in seg_by_day:
            seg_by_day[d] = (r.get("report_period") or "",
                             r.get("universe_version") or "",
                             r.get("universe_config") or "")

    fin_by_period: dict[str, list | None] = {}

    def _fin_for(day: str):
        """按「该期快照的报告期」取财务快照；取不到返回 None（不猜）。"""
        rp = (seg_by_day.get(day) or ("", "", ""))[0]
        if not rp:
            return None
        key = rp.split("（")[0].strip()          # 「2026-06-30（2026年 中报）」→「2026-06-30」
        if key not in fin_by_period:
            try:
                rows = fetch_em_financial(key)
                fin_by_period[key] = rows or None
                print(f"    财务快照 {key}: {len(rows)} 条（用于精确归类出池原因）")
            except Exception as e:
                fin_by_period[key] = None
                print(f"    [WARN] 财务快照 {key} 拉取失败，该类出池只能做粗分类: {e}")
        return fin_by_period[key]

    n = 0
    for i in range(1, len(days)):
        prev_d, cur_d = days[i - 1], days[i]
        cur_codes = {c for (d, c) in existing if d == cur_d and c}
        fin_rows = _fin_for(cur_d) if fetch_fin else None
        n += len(track_exits(existing, cur_d, cur_codes, fin_rows,
                             cur_seg=seg_by_day.get(cur_d), path=exit_path))
    if kept:
        _restore_exit_prices(exit_path, kept)
    return exit_path if n or os.path.exists(exit_path) else ""


def _restore_exit_prices(path: str, kept: dict[tuple, dict]) -> None:
    """重建后把「出池后价格」相关列贴回，并保留本次未复现的历史记录（不静默丢数据）。"""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    price_cols = ("px_after_5d", "px_after_10d", "px_after_20d",
                  "ret_after_5d", "ret_after_10d", "ret_after_20d", "priced_at")
    seen = set()
    for r in rows:
        k = (r.get("code"), r.get("exit_date"))
        seen.add(k)
        old = kept.get(k) or {}
        for c in price_cols:
            if old.get(c) not in (None, ""):
                r[c] = old[c]
    for k, old in kept.items():                 # 旧表有、本次重建没有的，照样写回
        if k not in seen:
            rows.append(old)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=EXIT_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in sorted(rows, key=lambda x: (x.get("exit_date") or "", x.get("code") or "")):
            w.writerow({k: r.get(k, "") for k in EXIT_FIELDS})


def backfill_exit_prices(exit_path: str = EXIT_CSV, limit: int = 0) -> dict:
    """用腾讯前复权日线，补齐出池股票在出池后的价格走势。

    这是量化幸存者偏差的直接手段：如果出池的股票后来跌得比留池的更多，
    那么「留池名单的历史收益」就是被系统性高估的，高估幅度等于这个差值。

    基准取**前复权收盘价**（与快照里的未复权实时价不同源），
    以保证收益率不受除权除息影响。取不到的留空，不填充。
    """
    if not os.path.exists(exit_path):
        return {"filled": 0, "total": 0}
    with open(exit_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return {"filled": 0, "total": 0}

    horizons = (5, 10, 20)
    filled = 0
    targets = [r for r in rows if r.get("priced_at") in (None, "")]
    if limit:
        targets = targets[:limit]

    for r in targets:
        code = r.get("code") or ""
        exit_date = r.get("exit_date") or ""
        if not code or not exit_date:
            continue
        sym = ("sh" if code.startswith(("6", "9")) else "sz") + code
        dates, closes = fetch_qq_kline(sym, days=320)
        if not dates:
            time.sleep(0.2)
            continue

        # 找到出池日（或之前最近的一个交易日）作为基准
        base_idx = None
        for i in range(len(dates) - 1, -1, -1):
            if dates[i] <= exit_date:
                base_idx = i
                break
        if base_idx is None or not closes[base_idx]:
            time.sleep(0.2)
            continue

        base = closes[base_idx]
        for h in horizons:
            j = base_idx + h
            key_px = f"px_after_{h}d"
            key_ret = f"ret_after_{h}d"
            if j < len(dates) and closes[j]:
                r[key_px] = closes[j]
                r[key_ret] = round(closes[j] / base - 1, 4)
            else:
                r[key_px] = ""
                r[key_ret] = ""
        # 只有拿到 5 日价格才算「已定价」——否则 10/20 日价格会随交易日推进而出现，
        # 提前标记会让这些记录被永久跳过。距出池超过 45 天仍取不到才标不可用。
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
        os.makedirs(os.path.dirname(exit_path) or ".", exist_ok=True)
        with open(exit_path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=EXIT_FIELDS, extrasaction="ignore")
            w.writeheader()
            for row in rows:
                w.writerow({k: row.get(k, "") for k in EXIT_FIELDS})
    return {"filled": filled, "total": len(rows)}


def exit_bias_summary(exit_path: str = EXIT_CSV) -> dict:
    """把出池后的价格走势汇总成「幸存者偏差幅度」。

    对比口径：出池股票在出池后 N 日的收益中位数。
    若显著为负，说明「留池名单」的收益被系统性高估。
    """
    if not os.path.exists(exit_path):
        return {"available": False, "reason": "exits.csv 不存在"}
    with open(exit_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return {"available": False, "reason": "尚无出池记录"}

    reasons: dict[str, int] = {}
    for r in rows:
        reasons[r.get("reason") or "未分类"] = reasons.get(r.get("reason") or "未分类", 0) + 1

    out: dict = {"available": True, "n_exits": len(rows), "reasons": reasons}
    for h in (5, 10, 20):
        vals = []
        for r in rows:
            v = r.get(f"ret_after_{h}d")
            try:
                vals.append(float(v))
            except (TypeError, ValueError):
                continue
        if vals:
            vals.sort()
            out[f"ret_after_{h}d"] = {
                "n": len(vals),
                "median_pct": round(vals[len(vals) // 2] * 100, 2),
                "mean_pct": round(sum(vals) / len(vals) * 100, 2),
                "min_pct": round(vals[0] * 100, 2),
                "max_pct": round(vals[-1] * 100, 2),
            }
        else:
            out[f"ret_after_{h}d"] = {"n": 0}
    return out


def append_snapshot(data: dict, path: str = SNAPSHOT_CSV,
                    fin_rows: list[dict] | None = None,
                    track_exit: bool = True) -> str:
    """把当日横截面追加进快照库（幂等：同日同代码覆盖，不产生重复行）。

    同时对比上一期池子，把出池股票记入 exits.csv（含出池原因）。
    """
    pool = data.get("pool") or []
    if not pool:
        return ""
    gen = data.get("generated") or {}
    date = gen.get("date") or datetime.now().strftime("%Y-%m-%d")
    tstr = gen.get("time") or datetime.now().strftime("%H:%M:%S")
    meta = data.get("meta") or {}
    report_period = meta.get("report_period")
    uhash = hashlib.md5(",".join(sorted(str(r.get("code") or "") for r in pool))
                        .encode("utf-8")).hexdigest()[:10]
    seg = resolve_universe_segment(pool, meta)

    existing = _read_snapshot_table(path)

    if track_exit:
        cur_codes = {str(r.get("code")) for r in pool if r.get("code")}
        try:
            track_exits(existing, date, cur_codes, fin_rows,
                        cur_seg=(report_period or "", seg[0], seg[1]), path=EXIT_CSV)
        except Exception as e:
            print(f"  [WARN] 出池追踪失败: {e}")

    for r in pool:
        if not r.get("code"):
            continue
        row = _snapshot_row(r, date, tstr, report_period, uhash, seg)
        existing[(date, str(r["code"]))] = row

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    rows = sorted(existing.values(), key=lambda x: (x.get("snapshot_date") or "", x.get("code") or ""))
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SNAPSHOT_FIELDS, extrasaction="ignore")
        w.writeheader()
        for row in rows:
            w.writerow({k: row.get(k, "") for k in SNAPSHOT_FIELDS})
    return path


def rebuild_snapshots_from_cache(path: str = SNAPSHOT_CSV) -> str:
    """从 cache/peg_data_*.json 历史文件回填快照库（含多口径 PEG 现场补算）。

    旧缓存没有 peg_cagr / peg_cons / ind_pct，这里用同样的公开公式现场补算，
    保证回填后的口径与当前版本一致。不修改原始缓存文件。
    """
    if not os.path.isdir(CACHE_DIR):
        return ""
    files = sorted(f for f in os.listdir(CACHE_DIR)
                   if f.startswith("peg_data_") and f.endswith(".json"))
    if not files:
        return ""
    if os.path.exists(path):
        os.remove(path)
    for fn in files:
        try:
            with open(os.path.join(CACHE_DIR, fn), encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"  [WARN] 跳过 {fn}: {e}")
            continue
        pool = data.get("pool") or []
        if not pool:
            continue
        add_peg_metrics(pool)          # 补算多口径（幂等：重复调用结果一致）
        add_industry_neutral(pool)     # 补算行业内分位
        append_snapshot(data, path, track_exit=False)
    return path


def ths_eps_forecast(code: str) -> dict | None:
    """同花顺机构一致预期：返回 {year: {eps, eps_min, eps_max, count}, ...} 或 None。
    字段全部取自接口返回的「预测年报每股收益」表（年度/机构数/最小/均值/最大）。"""
    # 实测路径：http://basic.10jqka.com.cn/{code}/worth.html（new/ 前缀已 301 废弃）
    url = f"http://basic.10jqka.com.cn/{code}/worth.html"
    r = ths_get(url)
    if r is None:
        return None
    try:
        text = r.content.decode("gbk", "ignore")
    except Exception:
        return None

    # 定位「预测年报每股收益」表格，提取 年度/机构数/最小/均值/最大
    m = re.search(r'预测年报每股收益.*?</caption>(.*?)</table>', text, re.S)
    if not m:
        return None
    table = m.group(1)
    forecast: dict[str, dict] = {}
    # 每行: <th>2026</th><td>46</td><td>65.02</td><td>68.70</td><td>77.85</td><td>8.46</td>
    for row in re.findall(r'<tr>(.*?)</tr>', table, re.S):
        cells = re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', row, re.S)
        if len(cells) < 5:
            continue
        try:
            year = int(re.sub(r"\D", "", cells[0]))
            count = int(re.sub(r"\D", "", cells[1]))
            eps_min = float(re.sub(r"[^\d.\-]", "", cells[2]))
            mean = float(re.sub(r"[^\d.\-]", "", cells[3]))
            eps_max = float(re.sub(r"[^\d.\-]", "", cells[4]))
        except ValueError:
            continue
        if mean > 0 and count > 0:
            forecast[str(year)] = {"eps": mean, "eps_min": eps_min, "eps_max": eps_max, "count": count}
    if not forecast:
        return None
    return forecast


# ─────────────────────────── 候选池与 PEG ───────────────────────────

INDUSTRY_QUOTA_RATIO = STRATEGY_PARAMS["industry_quota_ratio"]     # 单一行业在候选池中的上限占比（防止池子被单一行业垄断）
INDUSTRY_QUOTA_MIN = STRATEGY_PARAMS["industry_quota_min"]          # 单一行业配额下限（小行业至少给 4 个名额）

# ── 池子定义版本（时序分析的分段依据）──────────────────────────
# 筛选规则发生实质变更时必须递增本版本号。
# 理由：快照库的时序结论只能在「同一规则 + 同一报告期」的段内成立；
# 跨段比较会混入规则变更，结论无效。
# 实测教训（2026-09-10）：剔除金融上线当天池子换手 23%，报告期切换当天换手 48%，
# 而日常相邻期换手中位数是 0% —— 全部换手都来自「项目自己改了规则」，不是市场变化。
UNIVERSE_VERSION = "v2"          # v1=营收top120含金融；v2=剔金融/地产+单行业配额


def universe_config_hash(max_n: int, exclude_financial: bool,
                         quota_ratio: float = INDUSTRY_QUOTA_RATIO,
                         sort_key: str = "revenue_desc") -> str:
    """由池子构建的关键参数派生短哈希。

    与 UNIVERSE_VERSION 配合使用：版本号标识「第几代规则」，哈希标识「这一代的具体参数」。
    只改参数不改版本号时，哈希也能识别出差异。
    """
    raw = f"max_n={max_n}|excl_fin={int(bool(exclude_financial))}|quota={quota_ratio}|sort={sort_key}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:8]


def make_segment_id(universe_version: str, config_hash: str, report_period: str | None) -> str:
    """时序分析的最小可比单元 = 规则版本 + 参数哈希 + 报告期。

    同 segment_id 内的快照才允许直接做跨期比较。
    """
    rp = ""
    if report_period:
        m = re.search(r"\d{4}-\d{2}-\d{2}", str(report_period))
        rp = m.group(0) if m else str(report_period)
    return f"{universe_version}-{config_hash}@{rp or 'unknown'}"


def is_financial_industry(industry: str) -> bool:
    """金融/地产判定（公开行业分类关键词，非预测）。PEG 对杠杆经营行业适用性有限。"""
    return any(k in (industry or "") for k in STRATEGY_PARAMS["finance_industry_keywords"])


def build_candidates(fin_rows: list[dict], max_n: int,
                     exclude_financial: bool = True,
                     quota_ratio: float = INDUSTRY_QUOTA_RATIO) -> list[dict]:
    """粗筛：盈利 + 净利正增长 + ROE 为正 + 排除 ST/北交所，按营收规模选前 N。

    池子构成约束（防止主题偏位）：
      1. 默认剔除金融/地产行业（银行/保险/证券/多元金融/房地产）——杠杆经营，PEG 适用性有限；
      2. 单行业配额上限 max(INDUSTRY_QUOTA_MIN, quota_ratio × max_n)，
         避免「按营收排序」导致池子被银行、工业金属等单一行业垄断；
      3. 在配额约束下仍按营收规模降序（营收≈机构覆盖概率的代理变量）。
    """
    from collections import defaultdict

    candidates = []
    for r in fin_rows:
        code = str(r.get("SECURITY_CODE") or "")
        name = str(r.get("SECURITY_NAME_ABBR") or "")
        if not code or not name:
            continue
        # 排除 ST / 退市 / 北交所 / B股(200xxx深B、900xxx沪B)
        if is_excluded(name, code):
            continue
        try:
            eps = float(r.get("BASIC_EPS") or 0)
            sjltz = float(r.get("SJLTZ") or 0)
            roe = float(r.get("WEIGHTAVG_ROE") or 0)
            revenue = float(r.get("TOTAL_OPERATE_INCOME") or 0)
        except (TypeError, ValueError):
            continue
        if (eps <= STRATEGY_PARAMS["eps_min"]
                or sjltz <= STRATEGY_PARAMS["np_yoy_min_pct"]
                or roe <= STRATEGY_PARAMS["roe_min_pct"]):
            continue
        industry = str(r.get("BOARD_NAME") or "未知")
        if exclude_financial and is_financial_industry(industry):
            continue
        candidates.append({
            "code": code,
            "name": name,
            "industry": industry,
            "eps_q": eps,                      # 最新季报每股收益
            "np_yoy_pct": round(sjltz, 1),     # 最新季报归母净利同比(%)
            "rev_yoy_pct": round(float(r.get("YSTZ") or 0), 1),
            "roe_pct": round(roe, 1),
            "revenue": revenue,
        })

    # 行业配额 + 营收降序的贪心选取
    quota = max(INDUSTRY_QUOTA_MIN, int(max_n * quota_ratio))
    buckets: dict[str, list] = defaultdict(list)
    for c in candidates:
        buckets[c["industry"]].append(c)
    for b in buckets.values():
        b.sort(key=lambda x: x["revenue"], reverse=True)
    ptr = defaultdict(int)
    used = defaultdict(int)
    picked: list[dict] = []
    while len(picked) < max_n:
        best_ind, best_c = None, None
        for ind, b in buckets.items():
            if used[ind] >= quota or ptr[ind] >= len(b):
                continue
            c = b[ptr[ind]]
            if best_c is None or c["revenue"] > best_c["revenue"]:
                best_ind, best_c = ind, c
        if best_c is None:
            break
        ptr[best_ind] += 1
        used[best_ind] += 1
        picked.append(best_c)
    return picked


def build_candidates_fallback(universe: list[dict], max_n: int) -> list[dict]:
    """备用粗筛（东财财务数据不可用时降级）：PE>0 + 市值50~3000亿 + 排除 ST/北交所/B股。
    无 EPS/净利同比/ROE 字段（标 None），页面如实显示「—」，不编造财务数据。"""
    candidates = []
    for r in universe:
        code = str(r.get("code") or "")
        name = str(r.get("name") or "")
        if not code or not name:
            continue
        if is_excluded(name, code):
            continue
        pe = r.get("pe_ttm")
        mc = r.get("mcap_yi")
        if pe is None or pe <= 0 or pe > STRATEGY_PARAMS["pe_max_fallback"]:
            continue
        if (mc is None or mc < STRATEGY_PARAMS["mcap_min_yi"]
                or mc > STRATEGY_PARAMS["mcap_max_yi"]):
            continue
        candidates.append({
            "code": code, "name": name,
            "industry": "未知（数据源降级）",
            "eps_q": None, "np_yoy_pct": None, "rev_yoy_pct": None, "roe_pct": None,
            "sort_key": mc,         # 降级模式下用市值近似排序（不能叫 revenue，那是营收）
        })
    # universe 本身按市值降序，这里按市值再排一次保证顺序
    candidates.sort(key=lambda x: x["sort_key"], reverse=True)
    return candidates[:max_n]


def fetch_pe_pct(codes: list[str], current_pe: dict[str, float],
                 lookback_years: int = 3) -> dict[str, float]:
    """计算「当前 PE 处于近 N 年历史分位」（公开统计口径）：
    用 baostock 免费历史日线 peTTM（后复权），只统计 peTTM>0 的历史交易日，
    分位 = 历史 peTTM 小于当前值的天数占比 × 100（0% = 当前处于历史最低位）。
    带 JSON 缓存（cache/bt_pe3y.json）增量续跑；baostock 不可用时降级返回空（页面显示「—」）。
    注意：这是 PE 历史分位，非 PEG 分位（历史一致预期免费数据无法获取），页面已标注。"""
    cache_path = os.path.join(CACHE_DIR, "bt_pe3y.json")
    cached: dict[str, float] = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as f:
                cached = json.load(f)
        except Exception:
            cached = {}
    todo = [c for c in codes if c not in cached]
    if not todo:
        return {k: v for k, v in cached.items() if k in codes}

    # baostock 未安装 → 降级返回已有缓存（页面显示「—」）
    try:
        import baostock  # noqa: F401  仅检测可用性
    except ImportError:
        print("  [WARN] baostock 未安装，PE 历史分位使用本地缓存（缺失显示「—」）")
        return {k: v for k, v in cached.items() if k in codes}

    lg = bf.login()
    if lg is None or lg.error_code != "0":
        # ⚠️ 必须回退到已有缓存，而不是返回 {}：
        #    返回空会把历史上已经算好的分位整列抹成「—」，属于「用失败覆盖成功」的静默数据丢失。
        print(f"  [WARN] baostock 登录失败（{'timeout' if lg is None else lg.error_code}），"
              f"PE 历史分位回退到本地缓存 {len([c for c in codes if c in cached])}/{len(codes)} 只")
        return {k: v for k, v in cached.items() if k in codes}
    end_dt = datetime.now().strftime("%Y-%m-%d")
    start_dt = f"{datetime.now().year - lookback_years}-01-01"
    result = dict(cached)
    t0 = time.time()
    n_reconnect = 0
    consec_fail = 0
    for i, code in enumerate(todo, 1):
        sym = ("sh." if code.startswith(("6", "9")) else "sz.") + code
        # 看门狗 + 断流重连全部由 bs_fetch.query_robust 负责（唯一实现）。
        # 这里原本有一份**没有重连**的本地看门狗副本 —— 同一个 bug 回测那份修了、这份没修，
        # 结果静默丢股票，这正是 pe3y_pct 覆盖率长期只有 52% 的元凶之一。
        # adjustflag 用 "1" 与回测保持一致：本函数只取 peTTM（实测该字段与复权参数无关），
        # 但源码里写 "3" 会让粉丝误以为「未复权那个 bug 还没修完」。
        rows, ec, n_rc = bf.query_robust(sym, "date,peTTM", start_dt, end_dt,
                                         adjustflag="1")
        n_reconnect += n_rc
        vals = []
        for row in rows:
            if len(row) >= 2:
                try:
                    pe = float(row[1])
                    if pe > 0:
                        vals.append(pe)
                except (TypeError, ValueError):
                    continue
        cur = current_pe.get(code)
        if vals and cur and cur > 0:
            less = sum(1 for v in vals if v < cur)
            result[code] = round(less / len(vals) * 100, 1)
            consec_fail = 0
        elif ec == "0":
            consec_fail = 0          # 服务端正常应答但确实无历史数据（次新股等），不算失败
        else:
            consec_fail += 1
            if consec_fail >= 5:
                print("    [ERROR] 连续 5 只失败（重连后仍失败），判定链路已断，"
                      "PE 历史分位提前中止（已算出的保留）。")
                break
        if i % 40 == 0 or i == len(todo):
            print(f"    PE分位 {i}/{len(todo)} 完成 {len(result)} 重连 {n_reconnect}"
                  f" | 已用 {time.time()-t0:.0f}s")
            try:
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(result, f, ensure_ascii=False)
            except Exception:
                pass
    bf.logout()      # 带看门狗（bs.logout() 本身也会阻塞）
    try:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False)
    except Exception:
        pass
    print(f"    PE 历史分位缓存已保存: {cache_path}")
    return {k: v for k, v in result.items() if k in codes}


# ─────────────────────── v7 市场环境 / 资讯 / K线 数据管道 ───────────────────────
def fetch_idx_quotes() -> list[dict]:
    """腾讯指数行情：4 大指数现价/涨跌幅（1 次请求）。失败返回空列表（页面空态）。"""
    out = []
    try:
        url = "https://qt.gtimg.cn/q=" + ",".join(MARKET_INDICES.keys())
        data = tencent_get(url)
        for line in data.strip().split(";"):
            if "=" not in line or '"' not in line:
                continue
            vals = line.split('"')[1].split("~")
            if len(vals) < 33:
                continue
            out.append({
                "name": vals[1],
                "price": float(vals[3]) if vals[3] else None,
                "chg": float(vals[32]) if vals[32] else None,
            })
    except Exception as e:
        _health("腾讯指数行情", False, 0)
        return out
    _health("腾讯指数行情", bool(out), len(out))
    return out


def fetch_market_width(codes: list[str]) -> dict:
    """全市场涨跌家数（腾讯批量行情分批统计涨跌幅，公开统计）。
    涨停口径：涨幅≥9.8%（主板近似）；创业板/科创板 20% 涨停不单列（诚实口径标注在页面）。"""
    stat = {"up": 0, "down": 0, "flat": 0, "strong_up": 0, "strong_dn": 0, "n": 0}
    if not codes:
        return stat
    for i in range(0, len(codes), 200):
        batch = codes[i:i + 200]
        prefixed = []
        for c in batch:
            if c.startswith(("6", "9")):
                prefixed.append(f"sh{c}")
            else:
                prefixed.append(f"sz{c}")
        try:
            data = tencent_get("https://qt.gtimg.cn/q=" + ",".join(prefixed))
            for line in data.strip().split(";"):
                if "=" not in line or '"' not in line:
                    continue
                vals = line.split('"')[1].split("~")
                if len(vals) < 33:
                    continue
                try:
                    chg = float(vals[32])
                except ValueError:
                    continue
                stat["n"] += 1
                if chg > 0.001:
                    stat["up"] += 1
                    if chg >= 9.8:
                        stat["strong_up"] += 1
                elif chg < -0.001:
                    stat["down"] += 1
                    if chg <= -9.8:
                        stat["strong_dn"] += 1
                else:
                    stat["flat"] += 1
        except Exception:
            continue
    return stat


# ---------------------------------------------------------------- 六维打分（生成时关联）
# 打分产物属 score 插件（projects/panel-v2/data/panel_v2/score/latest.json）：
# 本页只**生成时读一次**把分数挂到 pool 上，页面/父页运行时不再取数，也不新增接口。
# score 插件一行不动；本文件只做只读消费。
SCORE_LATEST = str(
    (
        Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve()
        if os.environ.get("PANEL_V2_OUT_DIR")
        else (
            Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() / "panel_v2"
            if os.environ.get("PANEL_V2_DATA_DIR")
            else (Path(__file__).resolve().parents[3] / "data" / "panel_v2")
        )
    )
    / "score"
    / "latest.json"
)


def _parse_day(s) -> "date | None":
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
    except Exception:
        return None


def trading_day_gap(a, b) -> "int | None":
    """b 相对 a 相差几个交易日（只跳周末，不含法定节假日日历）。

    方向取保守：节假日不计会让差值偏大 → 更容易判成口径不一致而显示「—」，
    不会出现「本该隐藏却露出隔夜分」的反向错误。
    """
    da, db = _parse_day(a), _parse_day(b)
    if not da or not db:
        return None
    sign = 1 if db >= da else -1
    if sign < 0:
        da, db = db, da
    n = 0
    d = da
    while d < db:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return sign * n


def load_score_snapshot(path: str | None = None) -> dict:
    """读六维打分快照。缺失/损坏一律 ok=False + reason（页面显示「—」），不抛、不编。"""
    p = path or SCORE_LATEST
    out = {"ok": False, "path": p, "asof": None, "rows": {}, "cutoffs": [], "labels": [],
           "universe": None, "weights": {}, "caliber": "", "reason": "", "mtime": None}
    try:
        st = os.stat(p)
        out["mtime"] = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
        with open(p, encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        out["reason"] = "打分产物不存在"
        return out
    except Exception as e:
        out["reason"] = f"打分产物无法解析（{type(e).__name__}）"
        return out
    meta = raw.get("meta") or {}
    rows = raw.get("rows") or []
    if not isinstance(rows, list) or not rows:
        out["reason"] = "打分产物无 rows"
        return out
    by: dict[str, dict] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        code = str(r.get("code6") or "").strip()
        sc, gd = r.get("score"), r.get("grade")
        if len(code) != 6 or not code.isdigit() or sc is None:
            continue
        try:
            sc = float(sc)
        except (TypeError, ValueError):
            continue
        by[code] = {"score": round(sc, 1), "grade": (str(gd).strip() if gd else None)}
    cov = meta.get("coverage") or {}
    out.update({
        "ok": bool(by),
        "asof": (str(meta.get("asof") or "")[:10] or None),
        "rows": by,
        "cutoffs": meta.get("grade_cutoffs") or [],
        "labels": meta.get("grade_labels") or [],
        "universe": cov.get("universe"),
        "weights": meta.get("weights") or {},
        "caliber": str(meta.get("caliber") or ""),
        "reason": ("" if by else "打分产物里没有可用的 code6/score"),
    })
    return out


def attach_scores(data: dict, path: str | None = None) -> dict:
    """把六维打分挂到 pool 上（生成时关联，页面运行时不取数）。

    口径（2026-10-31）：
      · 只按 6 位代码精确匹配，不按名称/行业猜；
      · 两份产物各带 asof：PEG 数据日 vs 打分 asof。相差 > 1 个交易日 → 分数一律 None，
        页面显示「—」并在卡头写明差几天，不做隔夜补齐；
      · 缺失/损坏 → 同样 None，页面照常渲染；
      · 分数只用于显示：不参与 PEG 排序，不参与低估名单筛选。
    """
    snap = load_score_snapshot(path)
    gen = data.get("generated") or {}
    peg_asof = str(gen.get("date") or "")[:10] or None
    gap = trading_day_gap(peg_asof, snap.get("asof")) if (peg_asof and snap.get("asof")) else None
    meta = data.setdefault("meta", {})
    pool = data.get("pool") or []

    usable = bool(snap.get("ok")) and gap is not None and abs(gap) <= 1
    reason = ""
    if not snap.get("ok"):
        reason = snap.get("reason") or "打分产物不可用"
    elif gap is None:
        reason = "无法比对 asof（日期缺失或格式异常）"
    elif abs(gap) > 1:
        reason = (f"打分 asof {snap.get('asof')} 与本期数据 {peg_asof} 相差 {abs(gap)} 个交易日")

    hit = 0
    for r in pool:
        code = str(r.get("code") or "").strip()
        item = snap["rows"].get(code) if usable else None
        if item:
            r["score_total"] = item["score"]
            r["score_grade"] = item["grade"]
            hit += 1
        else:
            r["score_total"] = None
            r["score_grade"] = None

    meta["score"] = {
        "ok": usable,
        "asof": snap.get("asof"),
        "peg_asof": peg_asof,
        "gap_days": gap,
        "cutoffs": snap.get("cutoffs") or [],
        "labels": snap.get("labels") or [],
        "universe": snap.get("universe"),
        "weights": snap.get("weights") or {},
        "caliber": snap.get("caliber") or "",
        "path": snap.get("path"),
        "mtime": snap.get("mtime"),
        "n_pool": len(pool),
        "n_matched": hit,
        "reason": reason,
    }
    return data


def fetch_news_top(pool: list[dict], n: int = 10, per: int = 3) -> list[dict]:
    """低估池 TopN 个股新闻（东财 search-api，keyword=股票名）。失败跳过该股。"""
    out = []
    for r in pool[:n]:
        name = r.get("name", "")
        if not name:
            continue
        items = []
        try:
            param = {"uid": "", "keyword": name, "type": ["cmsArticleWebOld"], "client": "web",
                     "clientType": "web", "clientVersion": "curr",
                     "param": {"cmsArticleWebOld": {"searchScope": "default", "sort": "default",
                                                    "pageIndex": 1, "pageSize": per, "preTag": "", "postTag": ""}}}
            resp = _http_get(
                "https://search-api-web.eastmoney.com/search/jsonp",
                params={"cb": "x", "param": json.dumps(param, ensure_ascii=False)},
                headers={"User-Agent": UA, "Referer": "https://so.eastmoney.com/"},
                timeout=12,
            )
            txt = resp.text
            if txt.startswith("x("):
                data = json.loads(txt[2:-1])
                for a in ((data.get("result") or {}).get("cmsArticleWebOld") or [])[:per]:
                    u = a.get("url", "")
                    if u and u.startswith("/"):
                        u = "https://finance.eastmoney.com" + u
                    items.append({
                        "title": re.sub(r"<[^>]+>", "", a.get("title", "")).strip(),
                        "date": (a.get("date") or "")[:16],
                        "url": u,
                    })
        except Exception:
            pass
        if items:
            out.append({"code": r["code"], "name": name, "items": items})
        time.sleep(0.6)
    return out


def fetch_notices_top(pool: list[dict], n: int = 10, per: int = 3) -> list[dict]:
    """低估池 TopN 个股公告（东财公告接口，支持 stock_list 批量，1 次请求）。失败返回空列表。"""
    top = pool[:n]
    if not top:
        return []
    codes = ",".join(r["code"] for r in top)
    items = []
    try:
        params = {"sr": "-1", "page_size": str(n * per), "page_index": "1", "ann_type": "A",
                  "client_source": "web", "stock_list": codes}
        resp = _http_get("https://np-anotice-stock.eastmoney.com/api/security/ann",
                         params=params, headers={"User-Agent": UA}, timeout=15)
        for a in ((resp.json().get("data") or {}).get("list") or []):
            code = ((a.get("codes") or [{}])[0].get("stock_code")) or ""
            art = a.get("art_code") or ""
            items.append({
                "code": code,
                "title": a.get("title", ""),
                "date": (a.get("notice_date") or "")[:10],
                "url": f"https://data.eastmoney.com/notices/detail/{code}/{art}.html" if art else "",
            })
    except Exception:
        pass          # 健康检查由 main() 统一上报，这里不重复记（否则会出现 ok=0/fail=1 的矛盾行）
    return items


def compute_kline_stats(closes: list[float]) -> dict | None:
    """确定性统计（全部公开公式，零主观）：区间涨跌幅/现价百分位/MA5/20/60/RSI14/均线多头。"""
    if len(closes) < 20:
        return None
    cur = closes[-1]

    def chg(nd: int):
        if len(closes) <= nd or not closes[-1 - nd]:
            return None
        return (cur / closes[-1 - nd] - 1) * 100

    def ma(k: int):
        return sum(closes[-k:]) / k if len(closes) >= k else None

    def rsi(period: int = 14):
        if len(closes) <= period:
            return None
        gains = losses = 0.0
        for i in range(len(closes) - period, len(closes)):
            d = closes[i] - closes[i - 1]
            if d > 0:
                gains += d
            else:
                losses -= d
        if losses == 0:
            return 100.0 if gains > 0 else 50.0
        return 100 - 100 / (1 + gains / losses)

    lo, hi = min(closes), max(closes)
    m5, m20, m60 = ma(5), ma(20), ma(60)
    return {
        "chg20": round(chg(20), 2) if chg(20) is not None else None,
        "chg60": round(chg(60), 2) if chg(60) is not None else None,
        "pos_pct": round((cur - lo) / (hi - lo) * 100, 1) if hi > lo else 50.0,
        "ma5": round(m5, 2) if m5 else None,
        "ma20": round(m20, 2) if m20 else None,
        "ma60": round(m60, 2) if m60 else None,
        "ma_bull": bool(m5 and m20 and m60 and m5 > m20 > m60),
        "rsi14": round(rsi(), 1) if rsi() is not None else None,
    }


def fetch_qq_kline(sym: str, days: int = 60) -> tuple[list[str], list[float]]:
    """腾讯前复权日线（多域名降级）。返回 (dates, closes)；全部失败返回 ([], [])。

    为什么需要多域名：`web.ifzq.gtimg.cn` 在批量抓取后会触发腾讯 WAF，
    返回 HTTP 501 拦截页（非 JSON），导致整条 K 线链路静默失败。
    `proxy.finance.qq.com/ifzqgtimg` 返回**完全相同**的 qfqday 结构，可作为首选。
    实测（2026-09-10）：ifzq 返回 501、proxy 域名 200 正常。
    """
    path = f"appstock/app/fqkline/get?param={sym},day,,,{days},qfq"
    for host in (
        f"https://proxy.finance.qq.com/ifzqgtimg/{path}",
        f"https://web.ifzq.gtimg.cn/{path}",
    ):
        try:
            resp = _http_get(host, headers={"User-Agent": UA}, timeout=12)
            if resp.status_code != 200:
                continue
            k = ((resp.json().get("data") or {}).get(sym)) or {}
            kl = k.get("qfqday") or k.get("day") or []
            dates, closes = [], []
            for row in kl:
                if not row:
                    continue
                try:
                    closes.append(float(row[2]))
                    dates.append(str(row[0]))
                except (TypeError, ValueError, IndexError):
                    continue
            if dates and len(dates) == len(closes):
                return dates, closes
        except Exception:
            continue
    return [], []


def fetch_kline_batch(pool: list[dict], n: int = 10, days: int = 60) -> dict:
    """低估池 TopN 腾讯日线（前复权）+ 确定性统计。失败跳过该股（显示空态不造假）。"""
    out = {}
    for r in pool[:n]:
        code = r["code"]
        sym = ("sh" if code.startswith(("6", "9")) else "sz") + code
        dates, closes = fetch_qq_kline(sym, days=days)
        if len(closes) >= 20:
            stats = compute_kline_stats(closes)
            if stats:
                out[code] = {"name": r["name"],
                             "dates": dates[-60:], "closes": closes[-60:], "stats": stats}
        time.sleep(0.15)
    return out


def compute_peg(cands: list[dict], quotes: dict[str, dict]) -> list[dict]:
    """逐只拉一致预期，计算前向 PE 与 PEG。数据缺失标 None（不造假）。"""
    t_start = time.time()
    ths_ok = 0
    out = []
    for i, c in enumerate(cands, 1):
        code = c["code"]
        q = quotes.get(code, {})
        price = q.get("price") or 0
        forecast = ths_eps_forecast(code)
        if forecast:
            ths_ok += 1
        time.sleep(THS_MIN_INTERVAL)

        rec = {
            **c,
            "eps_q": em.get("eps_q") if em.get("eps_q") is not None else c.get("eps_q"),
            "roe_pct": em.get("roe_pct") if em.get("roe_pct") is not None else c.get("roe_pct"),
            "np_yoy_pct": em.get("np_yoy_pct") if em.get("np_yoy_pct") is not None else c.get("np_yoy_pct"),
            "rev_yoy_pct": em.get("rev_yoy_pct") if em.get("rev_yoy_pct") is not None else c.get("rev_yoy_pct"),
            "price": price if price > 0 else None,
            "change_pct": q.get("change_pct"),
            "pe_ttm": q.get("pe_ttm"),
            "pb": q.get("pb"),
            "mcap_yi": q.get("mcap_yi"),
            "turnover_pct": q.get("turnover_pct"),
            "eps_cur": None, "eps_next": None,
            "eps_min": None, "eps_max": None,
            "cagr_fwd2y_pct": None,
            "pe_fwd": None, "g_pct": None, "peg": None,
            "analyst_count": None, "data_ok": False,
        }

        if forecast:
            years = sorted(forecast.keys())
            cur_year = None
            for y in years:                      # 当前年份=报告年度最近一年
                if int(y) >= datetime.now().year - 1:
                    cur_year = y
                    break
            if cur_year is None and years:
                cur_year = years[-1]
            nxt = str(int(cur_year) + 1)
            fc_cur = forecast.get(cur_year)
            fc_next = forecast.get(nxt)
            if fc_cur and fc_cur["eps"] > 0:
                rec["eps_cur"] = round(fc_cur["eps"], 3)
                # 区间缺失就留 None（页面显示「—」）：用点估计冒充 min/max 会让
                # 「预测分歧度」被算成 0，等于编造了一个不存在的"高度一致"。
                _mn, _mx = fc_cur.get("eps_min"), fc_cur.get("eps_max")
                rec["eps_min"] = round(_mn, 3) if _mn else None
                rec["eps_max"] = round(_mx, 3) if _mx else None
                rec["analyst_count"] = fc_cur["count"]
                if price > 0:
                    rec["pe_fwd"] = round(price / fc_cur["eps"], 2)
                if fc_next and fc_next["eps"] > 0:
                    g = fc_next["eps"] / fc_cur["eps"] - 1
                    rec["eps_next"] = round(fc_next["eps"], 3)
                    rec["g_pct"] = round(g * 100, 1)
                    if rec["pe_fwd"] and g > 0:
                        rec["peg"] = round(rec["pe_fwd"] / (g * 100), 2)
                        rec["data_ok"] = True
                # 3 年复合增速 CAGR = (第t+2年预测EPS / 今年预测EPS)^(1/2) - 1（公开公式）
                fc_t2 = forecast.get(str(int(cur_year) + 2))
                if fc_t2 and fc_t2["eps"] > 0:
                    cagr = (fc_t2["eps"] / fc_cur["eps"]) ** 0.5 - 1
                    rec["cagr_fwd2y_pct"] = round(cagr * 100, 1)

        out.append(rec)
        status = f"{rec['peg']:.2f}" if rec["peg"] is not None else "N/A"
        print(f"  [{i}/{len(cands)}] {code} {c['name']:<8s} PE_fwd={rec['pe_fwd']} "
              f"G={rec['g_pct']}% PEG={status}")
    _health("同花顺一致预期", ths_ok > 0, ths_ok, elapsed=time.time() - t_start)
    return out


def compute_peg_from_eltdx(
    cands: list[dict],
    quotes: dict[str, dict],
    eltdx_map: dict[str, dict],
) -> list[dict]:
    """基于 ELTDX 实时行情 + F10 一致预期与估值分位计算多口径 PEG（与 compute_peg 同公式）。"""
    out = []
    for c in cands:
        code = c["code"]
        q = quotes.get(code, {})
        em = eltdx_map.get(code, {})
        price = q.get("price") or 0
        mcap_yi = em.get("mcap_yi") if em.get("mcap_yi") is not None else q.get("mcap_yi")
        rec = {
            **c,
            "eps_q": em.get("eps_q") if em.get("eps_q") is not None else c.get("eps_q"),
            "roe_pct": em.get("roe_pct") if em.get("roe_pct") is not None else c.get("roe_pct"),
            "np_yoy_pct": em.get("np_yoy_pct") if em.get("np_yoy_pct") is not None else c.get("np_yoy_pct"),
            "rev_yoy_pct": em.get("rev_yoy_pct") if em.get("rev_yoy_pct") is not None else c.get("rev_yoy_pct"),
            "price": price if price > 0 else None,
            "change_pct": q.get("change_pct"),
            "pe_ttm": em.get("pe_ttm") if em.get("pe_ttm") is not None else q.get("pe_ttm"),
            "pb": em.get("pb") if em.get("pb") is not None else q.get("pb"),
            "mcap_yi": mcap_yi,
            "turnover_pct": q.get("turnover_pct"),
            "pe3y_pct": em.get("pe3y_pct"),
            "pb_pct": em.get("pb_pct"),
            "eps_cur": None, "eps_next": None,
            "eps_min": None, "eps_max": None,
            "cagr_fwd2y_pct": None,
            "pe_fwd": None, "g_pct": None, "peg": None,
            "analyst_count": em.get("analyst_count"),
            "data_ok": False,
        }
        e0 = em.get("eps_cur")
        e1 = em.get("eps_next")
        e2 = em.get("eps_y2")
        if e0 is not None and e0 > 0:
            rec["eps_cur"] = round(e0, 3)
            rec["eps_min"] = round(em["eps_min"], 3) if em.get("eps_min") else None
            rec["eps_max"] = round(em["eps_max"], 3) if em.get("eps_max") else None
            if price > 0:
                rec["pe_fwd"] = round(price / e0, 2)
            if e1 is not None and e1 > 0:
                g = e1 / e0 - 1.0
                rec["eps_next"] = round(e1, 3)
                rec["g_pct"] = round(g * 100.0, 1)
                if rec["pe_fwd"] and g > 0:
                    rec["peg"] = round(rec["pe_fwd"] / (g * 100.0), 2)
                    rec["data_ok"] = True
            if e2 is not None and e2 > 0:
                cagr = (e2 / e0) ** 0.5 - 1.0
                rec["cagr_fwd2y_pct"] = round(cagr * 100.0, 1)
        out.append(rec)
    return out


def _spearman(a: list[float], b: list[float]) -> float | None:
    """斯皮尔曼秩相关系数（公开公式，含平均秩处理；样本 <5 返回 None）。"""
    n = len(a)
    if n < 5 or len(b) != n:
        return None

    def rankify(v):
        order = sorted(range(n), key=lambda i: v[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r

    ra, rb = rankify(a), rankify(b)
    ma, mb = sum(ra) / n, sum(rb) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    da = sum((x - ma) ** 2 for x in ra) ** 0.5
    db = sum((y - mb) ** 2 for y in rb) ** 0.5
    return num / (da * db) if da and db else None


def add_peg_metrics(pool: list[dict]) -> dict:
    """并列三种 PEG 口径（全部为公开公式）+ 口径一致性检验。

    口径定义（同一分子，不同分母）：
      PEG_1y   = 前向PE ÷ (明年一致预期增速 G × 100)      ← 原口径
      PEG_cagr = 前向PE ÷ (未来2年复合增速 CAGR × 100)
      PEG_cons = 前向PE ÷ (min(G, CAGR) × 100)            ← 保守口径，取更慢的增速

    一致性：三口径均有效的标的按各自 PEG 升序排名，rank_spread = max(rank) - min(rank)；
    容差 tol = max(3, 15%×样本数)，spread ≤ tol 记为「口径一致」。
    """
    for r in pool:
        pe_fwd, g, cagr = r.get("pe_fwd"), r.get("g_pct"), r.get("cagr_fwd2y_pct")
        r["peg_1y"] = r.get("peg")
        r["peg_cagr"] = round(pe_fwd / cagr, 2) if (pe_fwd and cagr and cagr > 0) else None
        positives = [v for v in (g, cagr) if v is not None and v > 0]
        r["peg_cons"] = round(pe_fwd / min(positives), 2) if (pe_fwd and positives) else None
        r["rank_spread"] = None
        r["peg_consistent"] = None

    trip = [r for r in pool if r["peg_1y"] and r["peg_cagr"] and r["peg_cons"]]
    n = len(trip)
    meta = {"n_triple": n, "rank_tol": None, "spearman_1y_cagr": None,
            "spearman_1y_cons": None, "consistent_n": None, "consistent_pct": None}
    if n >= 8:
        for key, tag in (("peg_1y", "_r1"), ("peg_cagr", "_r2"), ("peg_cons", "_r3")):
            for pos, i in enumerate(sorted(range(n), key=lambda i: trip[i][key]), 1):
                trip[i][tag] = pos
        tol = max(3, int(n * 0.15))
        for r in trip:
            sp = max(r["_r1"], r["_r2"], r["_r3"]) - min(r["_r1"], r["_r2"], r["_r3"])
            r["rank_spread"] = sp
            r["peg_consistent"] = sp <= tol
        for r in trip:
            for tag in ("_r1", "_r2", "_r3"):
                r.pop(tag, None)
        s1 = _spearman([r["peg_1y"] for r in trip], [r["peg_cagr"] for r in trip])
        s2 = _spearman([r["peg_1y"] for r in trip], [r["peg_cons"] for r in trip])
        ok_n = sum(1 for r in trip if r["peg_consistent"])
        meta.update({
            "rank_tol": tol,
            "spearman_1y_cagr": round(s1, 3) if s1 is not None else None,
            "spearman_1y_cons": round(s2, 3) if s2 is not None else None,
            "consistent_n": ok_n,
            "consistent_pct": round(ok_n / n * 100, 1),
        })
    return meta


def add_quantile_band(pool: list[dict], q: float = 0.20) -> dict:
    """低估名单分位数口径（替代 PEG<1 硬阈值）。

    规则：在「PEG 有效」标的中按 PEG 升序，取最低 q 比例作为「本期低估名单」。
    样本 <10 只时不分位（返回 selected=0），页面如实提示样本不足。
    返回 {q, threshold, n_valid, n_selected}。
    """
    pegs = sorted(r["peg"] for r in pool if r.get("peg") is not None)
    n = len(pegs)
    if n < 10:
        return {"q": q, "threshold": None, "n_valid": n, "n_selected": 0}
    k = max(1, int(round(n * q)))
    return {"q": q, "threshold": round(pegs[k - 1], 3), "n_valid": n, "n_selected": k}


def add_industry_neutral(pool: list[dict]) -> dict:
    """行业中性 PEG 分位 + 原始榜/中性榜重合度。

    行业内分位 = 该股 PEG 在所属行业有效样本中的百分位（0% = 行业内最低估）。
    行业有效样本 <3 时返回 None（显示「—」，样本不足不做统计）。
    重合度：原始榜（全池 PEG 最低 K）与中性榜（行业分位最低 K）按代码求交集比例。
    """
    buckets: dict[str, list[float]] = {}
    for r in pool:
        if r.get("peg") is not None:
            buckets.setdefault(r.get("industry") or "未知", []).append(r["peg"])
    for v in buckets.values():
        v.sort()
    for r in pool:
        r["ind_pct"] = None
        if r.get("peg") is None:
            continue
        lst = buckets.get(r.get("industry") or "未知") or []
        if len(lst) < 3:
            continue
        less = sum(1 for x in lst if x < r["peg"])
        r["ind_pct"] = round(less / len(lst) * 100)

    valid = [r for r in pool if r.get("peg") is not None]
    neutral_ok = [r for r in valid if r.get("ind_pct") is not None]
    k = max(1, int(round(len(valid) * 0.20))) if len(valid) >= 10 else 0
    overlap = None
    if k:
        raw_top = {r["code"] for r in sorted(valid, key=lambda x: x["peg"])[:k]}
        neu_top = {r["code"] for r in sorted(neutral_ok, key=lambda x: x["ind_pct"])[:k]}
        overlap = {"k": k, "raw_n": len(raw_top), "neutral_n": len(neu_top),
                   "hit_n": len(raw_top & neu_top),
                   "hit_pct": round(len(raw_top & neu_top) / len(raw_top) * 100, 1) if raw_top else None,
                   "raw_only": sorted(raw_top - neu_top)[:10],
                   "neutral_only": sorted(neu_top - raw_top)[:10]}
    return {"n_valid": len(valid), "n_neutral": len(neutral_ok), "overlap": overlap}


# 「未动」阈值：|修正幅度| ≤ 0.5% 记为未动。阈值公开且可复现，不做隐性调参。
REV_MOVE_THR = 0.005
# 行业修正中位数至少要有这么多只股票才给结论（样本不足宁可留空）
REV_IND_MIN = 3


def build_revision_radar(path: str = SNAPSHOT_CSV, lookback: int = 14,
                         move_thr: float = REV_MOVE_THR,
                         top_n: int = 6) -> dict:
    """一致预期修正雷达：分析师「今年 EPS」一致预期的时序变化（**描述性统计，非信号**）。

    为什么必须自建序列：机构一致预期的**历史值**免费接口拿不到（同花顺只给当前预测），
    本面板全部来自每日落库的快照。也就是说这是「用时间换来的数据」，
    样本长度 = 快照天数，**少于 2 个可比观测时直接返回空态，不给任何结论**。

    可比性铁律（与快照分段规则同源，违反即产生假信号）：
      eps_cur = 「今年（自然年）一致预期 EPS」，与当期筛选基准 report_period 绑定。
      只比较**同一 report_period** 的两个观测；跨报告期（如 8/28 的 2026-03-31 →
      8/31 的 2026-06-30）一律切断，否则会把「口径切换」误读成「分析师上修」。
      因此本面板报告的是**实际可比重叠窗口**，而不是固定的自然日窗口。

    输出：
      dist      上修/未动/下修 家数、占比、修正幅度中位数
      industry  行业修正中位数（样本 ≥ REV_IND_MIN 才给）
      stocks    上修 / 下修 Top-N
      neutral   行业中性化后分布 —— 分辨「真上修」与「整行业一起被上修」
    """
    tbl = _read_snapshot_table(path)
    if not tbl:
        return {"ok": False, "reason": "快照库为空，无法构建修正序列"}

    dates = sorted({k[0] for k in tbl if k[0]})
    if len(dates) < 2:
        return {"ok": False, "reason": f"快照仅 {len(dates)} 天，不足 2 个观测"}
    latest = dates[-1]
    win_start_lo = dates[max(0, len(dates) - lookback)]

    def _f(v):
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return f if f == f else None          # 过滤 NaN

    # 当期报告期：同一日的快照应当一致，取众数即可（不一致说明当日数据异常，直接放弃）
    rps = [tbl[k].get("report_period") for k in tbl if k[0] == latest]
    rps = [r for r in rps if r]
    if not rps:
        return {"ok": False, "reason": "最新快照缺少 report_period，无法判定可比口径"}
    latest_rp = max(set(rps), key=rps.count)
    if len(set(rps)) > 1:
        return {"ok": False, "reason": "最新快照报告期不一致（数据异常），拒绝计算"}

    # ── 本报告期内有哪些快照日（用于挑基准）──
    rp_dates = sorted({k[0] for k in tbl if tbl[k].get("report_period") == latest_rp})
    # ⚠️ 报告期切换的「首日」不参与做基准：那天同花顺的一致预期往往还没按新报告期收敛。
    #    实测 2026-08-31（切中报首日）中国中车 eps_cur = 0.8（对应 PE 7.6，明显偏低），
    #    9/1 起稳定在 0.5（PE 12.2，正常水位）——这是一次性重估，不是分析师渐进下修。
    #    若拿首日当基准，会把「口径收敛」记成「−37.5% 大幅下修」，凭空造出假信号。
    settle_gap = rp_dates[0] if len(rp_dates) > 1 else None
    cand_dates = [d for d in rp_dates if d != settle_gap and d < latest]
    n_settle_moved = 0                       # 首日→次日 一次性重估的只数（诊断用）
    if settle_gap and rp_dates and len(rp_dates) > 1:
        d_next = rp_dates[1]
        for _c in {k[1] for k in tbl if k[0] == latest}:
            _a, _b = tbl.get((settle_gap, _c)), tbl.get((d_next, _c))
            if not _a or not _b:
                continue
            _ea, _eb = _f(_a.get("eps_cur")), _f(_b.get("eps_cur"))
            if _ea and _eb and _ea > 0 and _eb > 0 and abs(_eb / _ea - 1.0) > move_thr:
                n_settle_moved += 1

    recs = []
    for (d, code), row in tbl.items():
        if d != latest:
            continue
        if row.get("report_period") != latest_rp:
            continue
        eps_now = _f(row.get("eps_cur"))
        if eps_now is None or eps_now <= 0:
            continue
        # 在同一 report_period 内，取回看窗口里**最早**的**已收敛**观测做基准
        base_d, base_eps = None, None
        for d2 in cand_dates:
            if d2 < win_start_lo:
                continue
            r2 = tbl.get((d2, code))
            if not r2 or r2.get("report_period") != latest_rp:
                continue
            e2 = _f(r2.get("eps_cur"))
            if e2 is None or e2 <= 0:
                continue
            base_d, base_eps = d2, e2
            break
        if base_eps is None:
            continue
        chg = eps_now / base_eps - 1.0
        recs.append({"code": code, "name": row.get("name") or code,
                     "industry": row.get("industry") or "未知",
                     "base_date": base_d, "eps_base": round(base_eps, 4),
                     "eps_now": round(eps_now, 4),
                     "chg_pct": round(chg * 100, 2),
                     "peg": _f(row.get("peg"))})

    if not recs:
        return {"ok": False,
                "reason": f"最新快照（{latest}·{latest_rp}）在同一报告期内找不到可比的历史观测，"
                          f"窗口 < {win_start_lo} 起仍无可比基准"}

    def _cls(v):
        if v > move_thr:
            return "up"
        if v < -move_thr:
            return "down"
        return "flat"

    for r in recs:
        r["cls"] = _cls(r["chg_pct"] / 100.0)

    n = len(recs)
    chgs = sorted(r["chg_pct"] for r in recs)
    med = chgs[n // 2] if n % 2 else (chgs[n // 2 - 1] + chgs[n // 2]) / 2
    dist = {"n": n, "up": sum(1 for r in recs if r["cls"] == "up"),
            "flat": sum(1 for r in recs if r["cls"] == "flat"),
            "down": sum(1 for r in recs if r["cls"] == "down"),
            "median_pct": round(med, 2), "move_thr_pct": round(move_thr * 100, 2)}
    for k in ("up", "flat", "down"):
        dist[k + "_pct"] = round(dist[k] / n * 100, 1)

    # ── 行业：中位数修正（样本不足留空，不倒推）──
    buckets: dict[str, list[float]] = {}
    for r in recs:
        buckets.setdefault(r["industry"], []).append(r["chg_pct"])
    industries = []
    for ind, vs in buckets.items():
        if len(vs) < REV_IND_MIN:
            continue
        vs2 = sorted(vs)
        m = vs2[len(vs2) // 2] if len(vs2) % 2 else (vs2[len(vs2) // 2 - 1] + vs2[len(vs2) // 2]) / 2
        industries.append({"industry": ind, "n": len(vs2), "median_pct": round(m, 2)})
    industries.sort(key=lambda x: -x["median_pct"])

    # ── 行业中性化：减去所属行业（全样本）中位数，看还剩多少"个股自身的修正" ──
    # ⚠️ 必须限定样本 ≥ REV_IND_MIN 的行业：只有 1 只股票的行业，其中位数就是它自己，
    #    相减后恒为 0，会把「真实的大幅修正」伪造成「未动」——这是会直接改变结论的假信号。
    ind_med = {}
    for ind, vs in buckets.items():
        if len(vs) < REV_IND_MIN:
            continue
        vs2 = sorted(vs)
        ind_med[ind] = (vs2[len(vs2) // 2] if len(vs2) % 2
                        else (vs2[len(vs2) // 2 - 1] + vs2[len(vs2) // 2]) / 2)
    n_neutral_ok = 0
    n_insufficient = 0
    for r in recs:
        m0 = ind_med.get(r["industry"])
        if m0 is None:
            r["chg_neutral_pct"] = None       # 行业样本不足 → 留空，不倒推、不填 0
            r["cls_neutral"] = None
            n_insufficient += 1
            continue
        v = round(r["chg_pct"] - m0, 2)
        r["chg_neutral_pct"] = v
        r["cls_neutral"] = _cls(v / 100.0)
        n_neutral_ok += 1
    neu = [r for r in recs if r["chg_neutral_pct"] is not None]
    neutral = {"n": n_neutral_ok, "n_insufficient": n_insufficient,
               "min_industry_n": REV_IND_MIN,
               "up": sum(1 for r in neu if r["cls_neutral"] == "up"),
               "flat": sum(1 for r in neu if r["cls_neutral"] == "flat"),
               "down": sum(1 for r in neu if r["cls_neutral"] == "down")}
    if n_neutral_ok:
        for k in ("up", "flat", "down"):
            neutral[k + "_pct"] = round(neutral[k] / n_neutral_ok * 100, 1)
    # 「原始看是上修、中性化后不算上修」的家数 —— 行业共同修正的伪装量
    neutral["masked_up"] = sum(1 for r in neu if r["cls"] == "up" and r["cls_neutral"] != "up")
    neutral["masked_down"] = sum(1 for r in neu if r["cls"] == "down" and r["cls_neutral"] != "down")
    # ⚠️ 方向必须分开记：把「原始显著 → 中性化后消失」和「原始不显著 → 中性化后显现」
    #    混在同一张榜里，会把含义相反的两件事说成一件事。
    camo = [r for r in neu if r["cls"] in ("up", "down") and r["cls_neutral"] == "flat"]
    reve = [r for r in neu if r["cls"] == "flat" and r["cls_neutral"] in ("up", "down")]
    _slim = lambda r: {"code": r["code"], "name": r["name"], "industry": r["industry"],
                       "raw_pct": r["chg_pct"], "neutral_pct": r["chg_neutral_pct"]}
    neutral["camouflage_n"] = len(camo)
    neutral["revealed_n"] = len(reve)
    neutral["camouflage_list"] = [_slim(r) for r in
                                  sorted(camo, key=lambda x: -abs(x["chg_pct"]))][:6]
    neutral["revealed_list"] = [_slim(r) for r in
                                sorted(reve, key=lambda x: -abs(x["chg_neutral_pct"] or 0))][:6]
    # ⚠️ 原始分布与中性化分布的分母不同（89 vs 45），直接对比百分比是错的。
    #    这里额外给出「可中性化子样本上的原始分布」，让前端能做同口径对照。
    if n_neutral_ok:
        sub = {"n": n_neutral_ok,
               "up": sum(1 for r in neu if r["cls"] == "up"),
               "flat": sum(1 for r in neu if r["cls"] == "flat"),
               "down": sum(1 for r in neu if r["cls"] == "down")}
        for k in ("up", "flat", "down"):
            sub[k + "_pct"] = round(sub[k] / n_neutral_ok * 100, 1)
        neutral["dist_matched"] = sub

    up_top = sorted(recs, key=lambda x: -x["chg_pct"])[:top_n]
    down_top = sorted(recs, key=lambda x: x["chg_pct"])[:top_n]
    base_dates = sorted({r["base_date"] for r in recs})
    return {"ok": True, "latest": latest, "report_period": latest_rp,
            "base_date": base_dates[0] if len(base_dates) == 1 else f"{base_dates[0]}~{base_dates[-1]}",
            "n_base_dates": len(base_dates),
            "settle_gap": settle_gap, "n_settle_moved": n_settle_moved,
            "dist": dist, "industries": industries,
            "ind_top": industries[:5], "ind_bottom": industries[-5:][::-1],
            "up_top": up_top, "down_top": down_top,
            "neutral": neutral,
            "note": "描述性统计，不是交易信号；样本仅覆盖本快照库自建以来的交易日。"}


# ─────────────────────────── HTML 渲染 ───────────────────────────

def render_html(data: dict) -> str:
    """渲染自包含 HTML：JSON 内嵌 <script>，零外部依赖。
    UI：深空星空（静态绘制）+ 半透明面板 + 呼吸灯（合成层 opacity）+ 全图表 hover tooltip + 点击明细。
    性能约束（2026-10-31 实测后定型，别改回去）：
      · 不做大面积 backdrop-filter（只允许弹窗遮罩这种一次性浮层）
      · 不逐帧重绘全屏 canvas
      · 常驻动画只允许 opacity / transform（box-shadow、filter 动画会让主卡每帧重绘）
      · SVG hover 不用带 blur 的滤镜（drop-shadow），也不给 filter 加 transition
      · tooltip 不做每次 mousemove 的 innerHTML + getBoundingClientRect
    改这几项之前，先在 8810 估值页实际滚一遍再提交。
    数据逻辑：全部字段来自接口真实返回 / 公开公式（PEG、CAGR），缺失显示「—」。
    """
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>PEG 估值选股仪表盘 · 低估成长股雷达</title>
<script>
  // 主题早设（A4）：同步执行防闪色。?mode=light|dark 显式优先，无参数默认 dark。
  // 注意：正则不能用 \b 词边界（Python 串里会被吃成退格字符），改用字符类：
  // mode= 后面只可能是 light/dark 后跟 & 或串尾，匹配后核对完整词即可。
  (function () {
    var m = /[?&]mode=(light|dark)($|[&#])/.exec(location.search);
    document.documentElement.setAttribute("data-mode", m ? m[1] : "dark");
  })();
</script>
<style>
  /* ════════ 主题双档（2026-10-31 改版）════════
     面板 themes.css 有 7 套主题，产物页不逐 token 映射（双源不可维护），
     只出「深/浅」两档：深档对齐夜航 slate 阶气质，浅档对齐月白（白卡+阴影分层+无边框）。
     面板壳读主题明暗后经 ?mode=light|dark 传入；裸开默认 dark（维持原观感）。
     语义色相铁律不变：--up/--red=红系涨、--down/--green=绿系跌。 */
  :root, [data-mode="dark"] {
    --bg: #10151f; --panel: rgba(20,27,42,.86); --panel2: #1a2233;
    --card: #1b2334; --card-soft: rgba(26,34,51,.92);
    --border: rgba(120,160,220,.18); --line-soft: rgba(120,160,220,.10);
    --text: #e7ecf5; --sub: #9db0c9;
    --green: #35c97f; --red: #ff5b62; --amber: #ffc857; --blue: #4da3ff;
    --purple: #b48eff; --cyan: #4cc2ff;
    --na: #6e7d94;              /* 数据不可用/次要灰 */
    --pin-stroke: #0d1320;      /* 散点四角标/钉住名称的描边色，随主题翻转 */
    --pin-text: #eef3fb;        /* 钉住名称文字色 */
    --star: #dfe9ff;            /* 星空粒子色（浅档 transparent → 不画） */
    --th-bg: rgba(24,32,50,.98); --row-line: rgba(120,160,220,.10);
    --shadow-card: 0 10px 40px rgba(0,0,0,.35); --shadow-pop: 0 24px 80px rgba(0,0,0,.6);
    --glow: 1;                  /* 深档保留呼吸灯/发光 */
  }
  [data-mode="light"] {
    --bg: #f5f5f7; --panel: #ffffff; --panel2: #f2f2f5;
    --card: #ffffff; --card-soft: #ffffff;
    --border: rgba(0,0,0,.08); --line-soft: rgba(0,0,0,.06);
    --text: #1d1d1f; --sub: #6e6e73;
    --green: #0a6c3b; --red: #c8121b; --amber: #8a6100; --blue: #0067cc;
    --purple: #6750a4; --cyan: #0063c5;
    --na: #8e8e93;
    --pin-stroke: #ffffff;
    --pin-text: #1d1d1f;
    --star: transparent;        /* 浅档不画星空 */
    --th-bg: #fafafa; --row-line: rgba(0,0,0,.06);
    --shadow-card: 0 1px 2px rgba(0,0,0,.06), 0 8px 24px rgba(0,0,0,.08);
    --shadow-pop: 0 2px 6px rgba(0,0,0,.08), 0 18px 48px rgba(0,0,0,.14);
    --glow: 0;                  /* 浅档去呼吸灯/发光：安静气质 + 省合成 */
  }
  * { margin: 0; padding: 0; box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  body {
    background: radial-gradient(1200px 800px at 75% -10%, rgba(77,163,255,.07), transparent 60%),
                radial-gradient(1000px 700px at -10% 40%, rgba(180,142,255,.05), transparent 55%),
                radial-gradient(900px 600px at 110% 85%, rgba(53,201,127,.04), transparent 60%),
                var(--bg);
    color: var(--text); min-height: 100vh;
    font-family: -apple-system, "PingFang SC", "Microsoft YaHei", "Segoe UI", sans-serif;
    overflow-x: hidden;
  }
  ::-webkit-scrollbar { width: 9px; height: 9px; }
  ::-webkit-scrollbar-thumb { background: var(--border); border-radius: 8px; }
  ::-webkit-scrollbar-thumb:hover { background: var(--sub); }
  ::-webkit-scrollbar-track { background: transparent; }

  #starfield { position: fixed; inset: 0; z-index: 0; pointer-events: none; }
  [data-mode="light"] #starfield { display: none; }   /* 浅档不画星空 */
  .wrap { position: relative; z-index: 1; max-width: 1320px; margin: 0 auto; padding: 20px 20px 90px; }

  header { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 6px 14px; margin-bottom: 10px; }
  h1 {
    font-size: 20px; font-weight: 700; letter-spacing: .3px; color: var(--text);
    /* 改版：去渐变字+drop-shadow（不产信息，且是绘制成本） */
  }
  h1 .h1-sep { color: var(--blue); }
  .sub { color: var(--sub); font-size: 12px; }
  .market-line { margin-top: 3px; font-size: 12px; color: var(--sub); font-variant-numeric: tabular-nums; }
  .badges { display: flex; gap: 8px; flex-wrap: wrap; }
  .badge {
    font-size: 11px; padding: 3px 10px; border-radius: 999px;
    border: 1px solid var(--border); color: var(--sub);
    background: var(--panel2);
  }
  .badge.live { color: var(--green); border-color: var(--border); }

  /* KPI 网格：常驻 6 张一行（窄窗 3+3 / 2 列）；抽屉 7 张收在下方折叠条里 */
  .kpis { display: grid; grid-template-columns: repeat(6, 1fr); gap: 12px; margin-bottom: 10px; }
  @media (max-width: 1100px) { .kpis { grid-template-columns: repeat(3, 1fr); } }
  @media (max-width: 640px) { .kpis { grid-template-columns: repeat(2, 1fr); } }
  .kpi {
    --ac: var(--blue);
    position: relative; cursor: pointer;
    background: var(--card);
    border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px 10px;
    transition: transform .15s ease, border-color .15s ease;
  }
  [data-mode="dark"] .kpi { box-shadow: 0 0 0 transparent; }
  [data-mode="light"] .kpi { box-shadow: var(--shadow-card); border-color: transparent; }
  /* 呼吸灯（深档专用，浅档 --glow:0 关掉）：伪元素只动 opacity，走合成器不重绘主卡 */
  .kpi::after {
    content: ""; position: absolute; inset: -1px; border-radius: inherit; pointer-events: none;
    box-shadow: 0 0 28px color-mix(in srgb, var(--ac) 40%, transparent), inset 0 0 16px color-mix(in srgb, var(--ac) 10%, transparent);
    opacity: 0; will-change: opacity;
    animation: kpiGlow 3.4s ease-in-out infinite;
    animation-play-state: paused;
  }
  [data-mode="dark"] .kpi::after { animation-play-state: running; }
  [data-mode="light"] .kpi::after { animation: none; }
  .kpi:hover { transform: translateY(-2px); border-color: var(--ac); }
  .kpi .kpi-head { display: flex; justify-content: space-between; align-items: center; }
  .kpi .label { color: var(--sub); font-size: 12px; letter-spacing: .3px; }
  .kpi .value {
    font-size: 24px; font-weight: 800; margin-top: 4px;
    font-variant-numeric: tabular-nums; color: var(--ac);
  }
  .kpi .hint { color: var(--sub); font-size: 10.5px; margin-top: 2px; }
  .kpi .kpi-tip { color: var(--sub); font-size: 10px; margin-top: 6px; opacity: .75; }
  .pulse-dot {
    width: 7px; height: 7px; border-radius: 50%;
    background: var(--ac);
    animation: dot 1.8s ease-in-out infinite;
  }
  [data-mode="light"] .pulse-dot { animation: none; opacity: .55; }
  @keyframes kpiGlow {
    0%, 100% { opacity: 0; }
    50% { opacity: 1; }
  }
  @keyframes dot {
    0%, 100% { transform: scale(1); opacity: .75; }
    50% { transform: scale(1.55); opacity: 1; }
  }

  /* KPI 抽屉：其余 7 张指标折叠条（改版新增） */
  .kpi-drawer { background: var(--card); border: 1px solid var(--border); border-radius: 10px; margin-bottom: 18px; overflow: hidden; }
  [data-mode="light"] .kpi-drawer { border-color: transparent; box-shadow: var(--shadow-card); }
  .kpi-drawer > button {
    width: 100%; display: flex; align-items: center; gap: 8px;
    background: none; border: 0; color: var(--sub); font-size: 12px;
    font-family: inherit; padding: 8px 14px; cursor: pointer;
  }
  .kpi-drawer > button:hover { color: var(--blue); }
  .kpi-drawer .caret { display: inline-block; transition: transform .2s ease; }
  .kpi-drawer.open .caret { transform: rotate(180deg); }
  .kpi-drawer .more-kpis { display: none; grid-template-columns: repeat(7, 1fr); gap: 10px; padding: 4px 14px 12px; }
  .kpi-drawer.open .more-kpis { display: grid; }
  @media (max-width: 1100px) { .kpi-drawer .more-kpis { grid-template-columns: repeat(4, 1fr); } }
  @media (max-width: 640px) { .kpi-drawer .more-kpis { grid-template-columns: repeat(2, 1fr); } }
  .kpi-drawer .more-kpis .kpi { background: var(--panel2); padding: 10px 12px 8px; }
  .kpi-drawer .more-kpis .value { font-size: 18px; }
  .kpi-drawer .more-kpis .kpi-tip { display: none; }

  /* 面板不再做 backdrop-filter：十几块大面积面板的实时模糊是滚动时最大的合成开销，
     背景本身是静态深色径向渐变，去掉模糊后用更实的底色补偿，观感几乎不变。 */
  .panel {
    position: relative;
    background: var(--card);
    border: 1px solid var(--border); border-radius: 10px; padding: 16px 18px;
    margin-bottom: 14px;
    box-shadow: var(--shadow-card);
  }
  [data-mode="light"] .panel { border-color: transparent; box-shadow: var(--shadow-card); }
  .panel h2 {
    font-size: 15px; margin-bottom: 12px; font-weight: 700;
    display: flex; align-items: center; gap: 8px;
  }
  .panel h2::before { content: ""; width: 4px; height: 15px; border-radius: 2px; background: var(--blue); }
  .panel h2 span { color: var(--sub); font-weight: 400; font-size: 12px; margin-left: 2px; }

  .toolbar { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-bottom: 13px; }
  .toolbar input, .toolbar select {
    background: var(--panel2); border: 1px solid var(--border); color: var(--text);
    border-radius: 8px; padding: 7px 12px; font-size: 13px; outline: none; transition: border-color .2s;
  }
  .toolbar input:focus, .toolbar select:focus { border-color: var(--blue); box-shadow: 0 0 0 3px color-mix(in srgb, var(--blue) 15%, transparent); }
  .chip {
    background: var(--panel2); border: 1px solid var(--border); color: var(--sub);
    border-radius: 999px; padding: 5px 13px; font-size: 12px; cursor: pointer; transition: all .18s;
  }
  .chip:hover { border-color: var(--blue); color: var(--text); }
  .chip.on { background: color-mix(in srgb, var(--blue) 15%, transparent); border-color: var(--blue); color: var(--blue); font-weight: 700; }

  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { padding: 8px 9px; text-align: right; white-space: nowrap; border-bottom: 1px solid var(--row-line); font-variant-numeric: tabular-nums; }
  th { color: var(--sub); font-weight: 600; font-size: 11.5px; cursor: pointer; user-select: none; position: sticky; top: 0; background: var(--th-bg); z-index: 2; }
  th:hover { color: var(--text); }
  td.l, th.l { text-align: left; }
  /* 冻结身份列（E1）：勾选/#/代码/名称/行业，横向滚动时恒在（th 与 td 分开配底色防透字） */
  .fz { position: sticky; z-index: 3; }
  th.fz { z-index: 4; background: var(--th-bg); }
  td.fz { background: var(--card); }
  tbody tr:hover td.fz { background: var(--panel2); }
  .fz0 { left: 0; } .fz1 { left: 36px; } .fz2 { left: 76px; } .fz3 { left: 132px; } .fz4 { left: 208px; }
  th.fz.fz4, td.fz.fz4 { box-shadow: 2px 0 0 var(--border); }   /* 冻结区右描边 */
  /* v6：取消列折叠——放得下就全放，放不下横滚（主人：折叠的前提是放不下） */
  .col-adv { display: table-cell; }
  .up { color: var(--red); } .down { color: var(--green); }
  .peg-ok { color: var(--green); font-weight: 700; }
  .peg-mid { color: var(--amber); }
  .peg-bad { color: var(--red); }
  .na { color: var(--na); }
  .neg { color: var(--na); font-style: italic; cursor: help; }
  .warn-ic { color: var(--amber); cursor: help; }
  /* 粗筛列的报告期口径标签：随数据下发，让「净利同比」这类口径敏感的列自带口径说明 */
  .th-rp {
    display: inline-block; margin-left: 4px; padding: 1px 5px; border-radius: 4px;
    font-size: 9.5px; font-weight: 500; letter-spacing: .2px; vertical-align: 1px;
    color: var(--cyan); background: color-mix(in srgb, var(--cyan) 12%, transparent);
    border: 1px solid color-mix(in srgb, var(--cyan) 32%, transparent); cursor: help; white-space: nowrap;
  }
  .tag-ok { display:inline-block; padding:1px 7px; border-radius:6px; font-size:11px; color:var(--green); background:color-mix(in srgb, var(--green) 13%, transparent); border:1px solid color-mix(in srgb, var(--green) 35%, transparent); cursor:help; }
  .tag-warn { display:inline-block; padding:1px 7px; border-radius:6px; font-size:11px; color:var(--amber); background:color-mix(in srgb, var(--amber) 13%, transparent); border:1px solid color-mix(in srgb, var(--amber) 35%, transparent); cursor:help; }
  .meta-note { margin:10px 0 0; padding:10px 14px; border-radius:10px; font-size:12px; line-height:1.75; color:var(--sub); background:color-mix(in srgb, var(--blue) 6%, transparent); border:1px solid var(--border); }
  .meta-note b { color:var(--text); }
  .notice-strip { margin:0 0 14px; padding:11px 15px; border-radius:10px; font-size:12.5px; line-height:1.7; color:var(--amber); background:color-mix(in srgb, var(--amber) 8%, transparent); border:1px solid color-mix(in srgb, var(--amber) 32%, transparent); }
  .rank { display: inline-flex; width: 23px; height: 23px; border-radius: 7px; align-items: center; justify-content: center; font-size: 12px; background: var(--panel2); color: var(--sub); border: 1px solid var(--border); }
  .rank.top { background: color-mix(in srgb, var(--green) 15%, transparent); color: var(--green); border-color: color-mix(in srgb, var(--green) 40%, transparent); }
  tbody tr { cursor: default; }
  tbody tr:hover { background: color-mix(in srgb, var(--blue) 10%, transparent); }
  tbody tr.is-sel { background: color-mix(in srgb, var(--blue) 13%, transparent); box-shadow: inset 3px 0 0 var(--blue); }
  tbody tr.is-sel:hover { background: color-mix(in srgb, var(--blue) 19%, transparent); }
  /* 只有股票名是可点入口（整行点击跳 K 线太容易误触） */
  .nm-link { cursor: pointer; }
  .nm-link:hover { color: var(--cyan); text-decoration: underline; text-underline-offset: 3px; }
  .btn-lens {
    background: var(--panel2); border: 1px solid var(--border); color: var(--cyan);
    width: 26px; height: 24px; border-radius: 6px; cursor: pointer; font-size: 13px; line-height: 1;
    transition: all .15s;
  }
  .btn-lens:hover { border-color: var(--cyan); }
  .chk { width: 15px; height: 15px; accent-color: var(--blue); cursor: pointer; }

  /* 画像组头（F2）：5 组编组的节奏锚 */
  .grp-head { display: flex; align-items: center; gap: 10px; margin: 18px 0 10px; }
  .grp-head b { font-size: 13px; color: var(--text); }
  .grp-head .grp-rule { flex: 1; height: 1px; background: var(--border); }
  .grp-head .grp-cnt { font-size: 11px; color: var(--sub); }
  .grp-head .grp-diag { font-size: 11px; color: var(--amber); }
  .charts { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
  .charts-2 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; align-items: start; }
  .charts .panel, .charts-2 .panel { margin-bottom: 0; }
  @media (max-width: 1100px) { .charts { grid-template-columns: repeat(2, 1fr); } .charts-2 { grid-template-columns: 1fr; } }
  @media (max-width: 720px) { .charts { grid-template-columns: 1fr; } }
  /* 可点元素必须有明确反馈（2026-10-31 主人：看不出哪里能点）。
     hover 用单元素描边 + 提亮 + 外发光：无 transition，每次 hover 只重绘一次，
     不像旧版那样用 filter 过渡（扫过百来个点时每帧重建滤镜位图）。 */
  .panel svg circle, .panel svg rect, .panel svg line { cursor: pointer; }
  .panel svg circle:hover, .panel svg rect:hover {
    filter: brightness(1.35) drop-shadow(0 0 4px rgba(255,255,255,.85));
  }
  [data-mode="light"] .panel svg circle:hover, [data-mode="light"] .panel svg rect:hover {
    filter: brightness(1.18) drop-shadow(0 0 3px rgba(0,0,0,.35));
    stroke: rgba(0,0,0,.55); stroke-width: 1.5;
  }
  .panel svg circle:hover:not([fill="none"]), .panel svg rect:hover {
    stroke: rgba(255,255,255,.9); stroke-width: 1.5;
  }
  .panel svg line:hover { filter: brightness(1.6); }
  .panel svg circle:active, .panel svg rect:active { filter: brightness(1.65); }
  .muted { color: var(--sub); font-size: 12px; line-height: 1.8; }
  /* ── 预期修正雷达 ── */
  .rv-cols { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 22px; }
  @media (max-width: 860px) { .rv-cols { grid-template-columns: 1fr; } }
  .rv-row {
    display: grid; grid-template-columns: 62px 1fr 74px; align-items: center; gap: 9px;
    padding: 5px 0; border-bottom: 1px dashed var(--row-line); font-size: 12px;
  }
  .rv-row:last-child { border-bottom: none; }
  .rv-row .rv-name { color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .rv-row .rv-num { text-align: right; font-family: "SF Mono", Menlo, Consolas, monospace; font-size: 11.5px; }
  .rv-bar-wrap { position: relative; height: 9px; background: var(--panel2); border-radius: 5px; overflow: hidden; }
  .rv-bar { position: absolute; top: 0; bottom: 0; border-radius: 5px; }
  .rv-up { background: linear-gradient(90deg, rgba(255,92,122,.5), var(--red)); }
  .rv-down { background: linear-gradient(90deg, rgba(63,214,143,.5), var(--green)); }
  .rv-mid { left: 50%; top: -2px; bottom: -2px; width: 1px; background: rgba(143,163,191,.5); position: absolute; }
  .rv-badge {
    display: inline-block; padding: 1px 7px; border-radius: 20px; font-size: 10.5px;
    border: 1px solid currentColor; margin-right: 6px;
  }
  .rv-legend { color: var(--sub); font-size: 11px; line-height: 1.9; margin-top: 10px; }
  .rv-cmp { display: grid; grid-template-columns: 1fr auto 1fr; gap: 12px; align-items: center; margin: 12px 0 6px; }
  .rv-cmp-box { text-align: center; padding: 12px 8px; border-radius: 10px; border: 1px solid var(--border); background: var(--panel2); }
  .rv-cmp-box .t { color: var(--sub); font-size: 11px; margin-bottom: 6px; }
  .rv-cmp-box .v { font-size: 19px; font-weight: 700; font-family: "SF Mono", Menlo, Consolas, monospace; }
  .rv-cmp-box .s { color: var(--sub); font-size: 10.5px; margin-top: 4px; }
  .rv-warn {
    margin-top: 12px; padding: 11px 14px; border-radius: 10px; font-size: 12px; line-height: 1.8;
    border: 1px solid color-mix(in srgb, var(--amber) 35%, transparent); background: color-mix(in srgb, var(--amber) 7%, transparent); color: var(--text);
  }
  .rv-empty {
    padding: 30px 20px; text-align: center; color: var(--sub); font-size: 13px; line-height: 2;
    border: 1px dashed var(--border); border-radius: 12px;
  }
  .formula {
    background: var(--panel2); border: 1px solid var(--border); border-radius: 10px;
    padding: 12px 15px; font-family: "SF Mono", Menlo, Consolas, monospace; font-size: 12px;
    color: var(--cyan); margin-bottom: 12px;
  }
  .empty { color: var(--amber); padding: 24px; text-align: center; font-size: 13px; }
  .legend { display: flex; gap: 15px; font-size: 12px; color: var(--sub); margin-bottom: 10px; flex-wrap: wrap; }
  .legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 5px; box-shadow: 0 0 6px currentColor; }

  .disclaimer { font-size: 11px; color: var(--na); margin-top: 26px; line-height: 1.8; }
  .foot { color: var(--sub); font-size: 12px; margin-top: 16px; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; }

  #tip {
    position: fixed; z-index: 300; pointer-events: none; display: none; max-width: 270px;
    left: 0; top: 0; will-change: transform;
    background: var(--card); border: 1px solid color-mix(in srgb, var(--blue) 45%, transparent); border-radius: 10px;
    padding: 10px 14px; font-size: 12px; line-height: 1.7; color: var(--text);
    box-shadow: var(--shadow-pop);
  }
  #tip b { color: var(--cyan); }

  .modal-mask {
    position: fixed; inset: 0; z-index: 250;
    background: rgba(3,6,12,.55); backdrop-filter: blur(4px);
    display: none; align-items: center; justify-content: center; padding: 20px;
  }
  [data-mode="light"] .modal-mask { background: rgba(29,29,31,.35); }
  .modal-mask.show { display: flex; animation: fadeIn .18s ease; }
  .modal {
    background: var(--card);
    border: 1px solid var(--border); border-radius: 14px;
    max-width: 780px; width: 100%; max-height: 86vh; overflow: hidden;
    box-shadow: var(--shadow-pop);
    display: flex; flex-direction: column;
    animation: pop .26s cubic-bezier(.2,1.4,.45,1);
  }
  @keyframes pop { from { transform: scale(.86) translateY(14px); opacity: 0; } }
  @keyframes fadeIn { from { opacity: 0; } }
  .modal .m-head { display: flex; justify-content: space-between; align-items: center; padding: 16px 20px; border-bottom: 1px solid var(--row-line); }
  .modal .m-title { font-size: 16px; font-weight: 800; color: var(--text); }
  .modal .m-sub { font-size: 12px; color: var(--sub); margin-top: 3px; }
  .modal .m-x {
    width: 30px; height: 30px; border-radius: 9px; border: 1px solid var(--border);
    background: var(--panel2); color: var(--sub); font-size: 15px; cursor: pointer; line-height: 1;
    transition: all .15s;
  }
  .modal .m-x:hover { color: var(--red); border-color: var(--red); }
  .modal .m-body { padding: 14px 20px; overflow-y: auto; }
  .modal .m-foot { padding: 12px 20px; border-top: 1px solid var(--row-line); font-size: 11px; color: var(--sub); }
  .detail-note { text-align: center; color: var(--sub); font-size: 11px; padding: 13px; }
  .calc-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px; margin-bottom: 14px; }
  .calc-cell { background: var(--panel2); border: 1px solid var(--border); border-radius: 10px; padding: 11px 12px; }
  .calc-cell .k { color: var(--sub); font-size: 10.5px; }
  .calc-cell .v { font-size: 17px; font-weight: 800; margin-top: 4px; color: var(--text); font-variant-numeric: tabular-nums; }

  .drawer {
    position: fixed; left: 0; right: 0; bottom: 0; z-index: 200;
    background: var(--card);
    border-top: 1px solid var(--border);
    box-shadow: var(--shadow-pop);
    transform: translateY(110%); transition: transform .3s cubic-bezier(.2,.9,.3,1);
    max-height: 46vh; overflow: auto;
  }
  .drawer.show { transform: translateY(0); }
  .drawer .d-head { display: flex; justify-content: space-between; align-items: center; padding: 13px 22px; border-bottom: 1px solid var(--row-line); }
  .drawer .d-title { font-size: 14px; font-weight: 700; }
  .drawer .d-title span { color: var(--cyan); }
  .drawer .d-close { background: var(--panel2); border: 1px solid var(--border); color: var(--sub); padding: 6px 16px; border-radius: 8px; font-size: 12px; cursor: pointer; }
  .drawer .d-close:hover { color: var(--text); }
  .drawer .d-body { padding: 12px 22px 20px; }

  .quad-hint { display: none; }   /* 四象限名已画进画布四角（2026-10-31） */

  /* ── v7 顶部 Tab 导航 ── */
  .tabs { display: flex; gap: 8px; margin: 12px 0 14px; flex-wrap: wrap; }
  .tab { background: var(--panel2); border: 1px solid var(--border); color: var(--sub); padding: 8px 16px; border-radius: 8px; font-size: 13px; font-weight: 600; cursor: pointer; transition: all .25s; }
  .tab:hover { color: var(--text); border-color: var(--blue); }
  .tab.on { background: color-mix(in srgb, var(--blue) 14%, transparent); border-color: var(--blue); color: var(--text); }
  .tab-view { display: block; }
  .tab-view[hidden] { display: none !important; }
  .guide { background: color-mix(in srgb, var(--blue) 6%, transparent); border: 1px solid var(--border); border-radius: 10px; padding: 10px 16px; font-size: 12.5px; color: var(--sub); line-height: 1.8; margin-bottom: 14px; }
  .guide b { color: var(--cyan); }
  /* 市场环境 */
  .idx-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 14px; }
  .idx-card { background: var(--panel2); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; }
  .idx-card .n { font-size: 12px; color: var(--sub); }
  .idx-card .p { font-size: 20px; font-weight: 800; margin: 4px 0 2px; font-variant-numeric: tabular-nums; }
  .idx-card .c { font-size: 12.5px; font-weight: 700; }
  .up { color: var(--red); } .down { color: var(--green); }
  .width-row { display: flex; align-items: center; gap: 10px; margin: 8px 0; font-size: 12.5px; }
  .width-row .lab { width: 56px; color: var(--sub); flex: none; }
  .width-bar { flex: 1; height: 14px; background: var(--panel2); border-radius: 7px; overflow: hidden; display: flex; }
  .width-bar i { display: block; height: 100%; }
  /* 事件资讯 */
  .news-item { display: flex; gap: 10px; padding: 9px 4px; border-bottom: 1px dashed var(--row-line); align-items: baseline; }
  .news-item:last-child { border-bottom: none; }
  .news-item .t { font-size: 13px; color: var(--text); text-decoration: none; flex: 1; line-height: 1.5; }
  .news-item .t:hover { color: var(--cyan); }
  .news-item .d { font-size: 11px; color: var(--sub); flex: none; font-variant-numeric: tabular-nums; }
  .news-item .s { font-size: 10.5px; color: var(--blue); flex: none; background: color-mix(in srgb, var(--blue) 10%, transparent); padding: 1px 7px; border-radius: 6px; }
  .news-sec { margin-bottom: 16px; }
  .news-sec h3 { font-size: 13px; color: var(--cyan); margin: 10px 0 6px; }
  .empty-tip { color: var(--amber); font-size: 12.5px; padding: 12px 4px; }
  /* 个股研究 K线卡 */
  .kline-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; }
  .kline-card { background: var(--panel2); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; }
  .kline-card .hd { display: flex; align-items: baseline; gap: 8px; margin-bottom: 8px; }
  .kline-card .hd .nm { font-size: 14px; font-weight: 800; }
  .kline-card .hd .cd { font-size: 11px; color: var(--sub); }
  .kline-card .hd .pg { margin-left: auto; font-size: 13px; font-weight: 800; }
  .kline-card svg { display: block; width: 100%; height: 74px; }
  .kline-stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin-top: 8px; }
  .kline-stats div { background: color-mix(in srgb, var(--blue) 6%, transparent); border-radius: 7px; padding: 6px 8px; font-size: 11px; color: var(--sub); }
  .kline-stats b { display: block; font-size: 12.5px; color: var(--text); margin-top: 2px; font-variant-numeric: tabular-nums; }
  @media (max-width: 900px) { .idx-grid { grid-template-columns: repeat(2, 1fr); } .kline-grid { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<canvas id="starfield"></canvas>

<div class="wrap">
  <header>
    <div>
      <h1>PEG 估值选股仪表盘<span class="h1-sep"> · </span>低估成长股雷达</h1>
      <div class="sub market-line" id="marketLine"></div>
    </div>
    <div class="badges">
      <span class="badge live">● 数据真实 · 无模拟</span>
      <span class="badge" id="genBadge">生成中…</span>
      <span class="badge" id="scoreBadge" style="display:none"></span>
      <span class="badge" id="modeBadge" style="display:none"></span>
    </div>
  </header>

  <div class="tabs">
    <button class="tab on" data-tab="scan" onclick="window.__switchTab('scan')">📊 估值扫描</button>
    <button class="tab" data-tab="revision" onclick="window.__switchTab('revision')">🧭 预期修正</button>
    <button class="tab" data-tab="news" onclick="window.__switchTab('news')">📰 事件资讯</button>
  </div>

  <div id="tab-scan" class="tab-view">
  <div class="kpis" id="kpis"></div>

  <!-- 其余 7 项指标抽屉（C7）：常驻 6 张之外的全部收纳于此，openDetail 交互不变 -->
  <div class="kpi-drawer" id="kpiDrawer">
    <button onclick="document.getElementById('kpiDrawer').classList.toggle('open')">
      其余 7 项指标 <span class="caret">▾</span>
      <span style="margin-left:auto;font-size:11px">点击卡片查看明细（交互同上）</span>
    </button>
    <div class="more-kpis" id="kpisMore"></div>
  </div>

  <!-- 读法声明折叠（B3）：纪律文案全文保留，首屏只留一行摘要 -->
  <details class="notice-strip" id="readmeBox">
    <summary style="cursor:pointer;font-weight:600">ⓘ 读法声明：本页是横截面画像，描述「今天这批股票长什么样」，不含预测能力证据 ▾</summary>
    <div style="margin-top:8px;font-weight:400">
    全站所有面板（分位统计、行业分位、增速陡峭、防御溢价、PE 历史分位）都是对当期数据的事实性统计，
    <b>不是</b>对未来的推断，也没有经过收益检验。要判断「低估是否真的对应未来收益」，需要多期 point-in-time 数据与专门的信号检验（RankIC / 分组单调性 / 换手与费用），本页不做这件事。
    </div>
  </details>
  <!-- 说明文字折叠（主人：没人看的介绍，影响观感就折叠掉）；异常态才自动展开 -->
  <details class="meta-note" id="scoreNoteBox" style="display:none">
    <summary style="cursor:pointer;font-weight:600" id="scoreNoteSum"></summary>
    <div id="scoreNote" style="margin-top:8px"></div>
  </details>
  <details class="meta-note" id="pmNoteBox">
    <summary style="cursor:pointer;font-weight:600">ⓘ 本期口径诊断<span id="pmNoteSum" style="font-weight:400;color:var(--sub)"></span> ▾</summary>
    <div id="pmNote" style="margin-top:8px"></div>
  </details>

  <div class="panel">
    <h2>PE-G 散点象限图<span>PEG = 前向PE ÷ (预期增速G×100) · 悬停看个股 · 点击：面板内开 K 线，单开联动下方表格</span></h2>
    <div class="toolbar" style="margin-bottom:10px">
      <span class="muted" style="font-size:12px">着色：</span>
      <button class="chip" id="scColor" onclick="window.__scToggle('color')">🎨 按PEG区间</button>
      <span class="muted" style="font-size:12px;margin-left:12px">X轴：</span>
      <button class="chip" id="scAxis" onclick="window.__scToggle('axis')">📏 线性</button>
      <!-- 2026-11-03 主人：去掉「钉住名称」开关——默认单击散点就是钉住/取消；开 K 线改走右键。 -->
      <span class="muted" style="font-size:12px;margin-left:auto">PEG=1 = 对角虚线 · 气泡大小 = 市值 · 单击散点钉住名称（再击取消，点空白清空）· 右键开 K 线</span>
    </div>
    <div class="legend">
      <span id="scLegend"></span>
    </div>
    <div id="scatterChart"></div>
  </div>

  <div class="panel">
    <h2>低估成长股池<span>按 PEG 升序 · 本期低估名单 = PEG 最低 <i>分位阈值见上方提示</i> · 点击表头排序 · 点行：面板内开 K 线，单开看 PEG 明细 · 勾选多只可对比</span></h2>
    <div class="toolbar">
      <input id="search" type="text" placeholder="🔍 搜索代码 / 名称 / 行业" style="width:210px">
      <select id="pegFilter">
        <option value="all">全部 PEG</option>
        <option value="lt1">PEG &lt; 1（低估）</option>
        <option value="lt15">PEG 1 ~ 1.5（合理）</option>
        <option value="gt15">PEG &gt; 1.5（偏贵）</option>
        <option value="na">数据不可用</option>
      </select>
      <span class="chip on" id="indFilterBar" style="display:none; color:var(--cyan); font-weight:700" onclick="window.__clearInd()">🏭 <span id="indFilterName"></span> ✕ 清除行业筛选</span>
      <span class="muted" id="tableInfo"></span>
      <span class="muted" id="selInfo"></span>
    </div>
    <div style="overflow-x:auto; max-height:560px; border-radius:10px;">
      <table id="poolTable">
        <thead><tr id="thead"></tr></thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
  </div>

  <!-- 画像分块（已精简：移除低估 TOP10 / 行业中性低估榜 / PEG 分布） -->
  <div class="grp-head"><b>① 分布</b><span class="grp-cnt">硬阈值分档 ≠ 分位名单</span><span class="grp-rule"></span><span class="grp-diag" id="overlapDiag"></span></div>
  <div class="panel chart-box">
    <h2>PEG 分层占比<span>PEG&lt;1/1.5 硬阈值分档 · 非分位名单口径 · 点击段看个股</span></h2>
    <div id="donutChart"></div>
  </div>

  <div class="grp-head"><b>③ 行业</b><span class="grp-cnt">2 图 + 走廊通栏</span><span class="grp-rule"></span></div>
  <div class="charts-2">
    <div class="panel chart-box">
      <h2>行业低估分布<span>本期低估名单内的股票数</span></h2>
      <div id="indChart"></div>
    </div>
    <div class="panel chart-box">
      <h2>行业平均 PEG<span>机构覆盖标的按行业聚合</span></h2>
      <div id="indPegChart"></div>
    </div>
  </div>
  <div class="panel">
    <h2>行业估值走廊<span>行业 PE 区间带 · 点个股看明细</span></h2>
    <div id="corridorChart"></div>
  </div>

  <div class="grp-head"><b>④ 交叉</b><span class="grp-cnt">2 图 · 大图</span><span class="grp-rule"></span></div>
  <div class="charts-2">
    <div class="panel chart-box">
      <h2>市值 × 增长 气泡<span>找大市值高增长</span></h2>
      <div id="bubbleChart"></div>
    </div>
    <div class="panel chart-box">
      <h2>估值 × 质量 四宫格<span>X=前向PE · Y=ROE · 中位数分割</span></h2>
      <div id="quadChart"></div>
    </div>
  </div>

  <div class="grp-head"><b>⑤ 监控</b><span class="grp-cnt">2 图 · 预警类样本少，风险项合一张表</span><span class="grp-rule"></span></div>
  <div class="charts-2">
    <div class="panel chart-box">
      <h2>风险标记<span>增速陡峭 + 防御溢价 · 点行开明细</span></h2>
      <div id="riskTable"></div>
    </div>
    <div class="panel chart-box">
      <h2>预测分歧度 TOP<span>机构预测区间 (max-min)/mean · 分歧大=不确定性高</span></h2>
      <div id="spreadChart"></div>
    </div>
  </div>
  <!-- 横截面画像声明（原通栏卡的文案全文保留，收进组头下的一行小字） -->
  <div class="muted" style="font-size:12px;line-height:1.7;margin:6px 2px 14px">
    以上 12 张图全部是当期数据的统计描述 · 不是预测 · 无收益检验：它们回答「今天这批股票在估值、增速、行业、市值、机构覆盖上如何分布」，
    任何一张图都<b>不能</b>用来推断"买入后会上涨"——那需要多期横截面 + 收益检验，属于另一个工具（信号检验）的职责。
  </div>

  <div class="panel">
    <h2>数据覆盖透视<span>池子偏大中盘？不是市场真相，是数据口径</span></h2>
    <div class="muted" style="margin-bottom:12px">
      <b>口径偏差说明：</b>PEG 依赖机构一致预期 EPS，而同花顺一致预期仅覆盖<b>机构跟踪的标的</b>（大中盘为主）——小盘成长股因覆盖不足<b>无法进入 PEG 计算</b>，
      所以低估池天然偏向大中盘。下方两张图展示当前候选池的<b>市值分布</b>与<b>机构覆盖分布</b>，帮你看清池子的"可见范围"。<b>结论：本工具的结论只适用于"有机构覆盖的股票"，不适用于全市场。</b>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:18px">
      <div id="covMcChart"></div>
      <div id="covAcChart"></div>
    </div>
  </div>

  <details class="panel" style="padding:0;margin-bottom:14px">
    <summary style="cursor:pointer;list-style:none;padding:14px 18px;font-size:15px;font-weight:700;display:flex;align-items:center;gap:8px">方法论与局限性<span class="muted" style="font-size:11px;font-weight:400">点击展开：公式 · 筛选标准 · 数据口径 · 三口径 PEG · 分位选池 · 行业中性化</span></summary>
    <div style="padding:0 18px 16px">
    <div class="formula">PEG_1y = 前向PE &divide; (明年增速G &times; 100) &nbsp;|&nbsp; PEG_cagr = 前向PE &divide; (未来2年CAGR &times; 100) &nbsp;|&nbsp; PEG_保守 = 前向PE &divide; (min(G, CAGR) &times; 100)<br>
      PE_fwd = 现价 &divide; 今年一致预期EPS &nbsp;|&nbsp; G = 明年一致预期EPS &divide; 今年一致预期EPS &minus; 1 &nbsp;|&nbsp; CAGR = (第t+2年EPS &divide; 今年EPS)^&frac12; &minus; 1</div>
    <div class="muted">
      <b>筛选标准：</b>报告期 <b>__RP_SHORT__</b> 盈利（EPS&gt;0.1）＋ 归母净利同比正增长 ＋ ROE&gt;3%；
      <b>默认剔除银行/保险/证券/多元金融/房地产</b>（杠杆经营，PEG 适用性有限）；单一行业配额上限约 8%（可调），避免池子被单一行业垄断。
      <b>注意：</b>候选池排序键仍是营收规模——它只是"机构覆盖概率"的代理变量，不是成长性度量，池子不等于"中国最好的成长股"。
      <b>数据口径：</b>PE/PB/市值取自腾讯实时行情；EPS 与机构数取自同花顺机构一致预期（预测均值）；净利同比/ROE 取自东财 <b>__RP_SHORT__</b>（最新已披露报告期），其同比口径随报告期变化（一季报=一季度累计同比、中报=半年度累计同比），<b>具体口径见表格中 ROE% / 净利同比% 列头的报告期标签</b>；跨报告期并排比较无效。
      <b>多口径 PEG：</b>同一个前向 PE 配三个不同的增速分母（1年G / 未来2年CAGR / 保守取更慢者）。
      只用一个增速口径会让"低估"结论依赖单年预测；三口径并列后，<b>口径一致性</b>（排名离散度 ≤ 容差）高的标的更稳健，出现「分歧」的标的应降低置信度。三个 PEG 中任一 &lt;1 都不代表"该买"，只说明该口径下未被充分定价。
      <b>低估名单（分位口径）：</b>不再用「PEG&lt;1」选池，改为在 PEG 有效标的中取<b>最低 20% 分位</b>作为本期名单，页面显示当期阈值。
      原因：本池 PEG&lt;1 的占比常达 60%，阈值没有区分度；有信息量的是相对排名。PEG 1 / 1.5 的绝对分档保留为<b>展示标签</b>，不参与选池。
      <b>行业中性化：</b>不同行业 PE 中枢天然不同（银行 5-8x vs 消费 20-40x），跨行业直接比 PEG 会系统性偏向低估值行业。因此每只股票计算<b>行业 PEG 分位</b>（该股 PEG 在所属行业内的百分位，0% = 行业内最低估；行业有效样本 &lt;3 时显示「—」，样本不足不做统计），「行业中性低估榜」按行业分位排序。
      <b>原始榜与中性榜的重合度</b>是关键诊断：重合度低说明原始榜单有相当部分是在<b>押低估值行业</b>，而不是在行业内部挑相对便宜的标的。本期重合度见顶部提示条。
      <b>增速持续性：</b>「增速陡峭预警」对比明年一致预期增速 G 与 2 年复合增速 CAGR——G 比 CAGR 高 &gt;10pct 说明预测曲线过度陡峭，PEG 低估可能含"增速虚高"水分，警惕预测下修。<i>（阈值 10pct 为作者自定义风险参数，非接口数据，可调）</i>
      <b>防御溢价：</b>「防御溢价监控」筛选 G&lt;8% 却 PEG≥3 的资产——市场为低增速的确定性支付高溢价（15-19x PE），PEG 越高代表避险情绪越极端，风险偏好修复时这类资产有均值回归压力。<i>（阈值 G&lt;8%/PEG≥3 为作者自定义风险参数，非接口数据，可调）</i>
      <b>估值×质量四宫格：</b>X=前向PE、Y=ROE，以<b>中位数</b>分割四象限（公开统计，无自定义阈值）——左上「低PE+高ROE」= 便宜好公司（质量维度与 PEG 的成长维度互补）。
      <b>预测分歧度：</b>（max−min)÷mean，取自已披露的同花顺预测区间——分歧越大，一致预期越不确定，PEG 可信度打折。
      <b>PE 历史分位：</b>当前 PE(TTM) 在近3年日线中的分位（仅统计 PE&gt;0 的历史日，公开统计口径）。<b>注意：这是 PE 历史分位，不是 PEG 分位</b>——历史一致预期免费数据无法获取，PE 低位只说明"比过去便宜"，不代表会上涨。
      <b>⚠️ 局限性（公开公认）：</b>① 亏损或增速≤0 的股票 PEG 无意义（本页已标「—」）；② 强周期股盈利波动大，PEG 参考意义弱；③ 金融股杠杆经营，PEG 适用性有限（已在候选池层面剔除）；④ 一致预期为机构预测，存在下修风险；⑤ 机构数极少（≤2 家）的标的预测可靠性差，页面已加 ⚠️ 标注；⑥ 行业分位在小样本行业的可比性弱；⑦ <b>本页没有任何收益检验</b>——面板展示的是当期横截面统计，不能读出"低估会涨"。
    </div>
  </details>

  <div class="disclaimer">
    ⚠️ 免责声明：本仪表盘仅为估值研究工具，数据来自公开接口，可能存在延迟或误差；PEG 基于机构一致预期，预测本身具有不确定性。
    指标结果不构成任何投资建议。市场有风险，投资需谨慎。数据缺失的个股显示「—」，不做任何填充。
  </div>
  <div class="foot">
    <span id="footGen"></span>    <span>数据真实性红线：缺失即显示「—」，绝不伪造 · 单文件自包含 · ?mode=light|dark 切主题</span>
  </div>
  </div><!-- /tab-scan -->

  <!-- ══════════ 预期修正雷达 ══════════
       本面板全部来自自建 point-in-time 快照库（机构一致预期的历史值免费接口拿不到）。
       定位是「描述性统计」：它记录分析师预期怎么变，不宣称能预测股价。 -->
  <div id="tab-revision" class="tab-view" hidden>
    <div class="panel">
      <h2>🧭 预期修正雷达<span>机构「今年 EPS」一致预期的时序变化 · 描述性统计，不是交易信号</span></h2>
      <div class="guide" id="revGuide"></div>
      <div class="kpis" id="revKpis"></div>
    </div>
    <div class="panel chart-box">
      <h2>行业修正中位数<span>只看样本 ≥3 只的行业 · 正=行业被整体上修</span></h2>
      <div id="revIndChart"></div>
    </div>
    <div class="rv-cols">
      <div class="panel chart-box">
        <h2>上修榜<span>一致预期上调幅度最大</span></h2>
        <div id="revUpList"></div>
      </div>
      <div class="panel chart-box">
        <h2>下修榜<span>一致预期下调幅度最大</span></h2>
        <div id="revDownList"></div>
      </div>
    </div>
    <div class="panel">
      <h2>行业中性化对照<span>分辨「真上修」与「整个行业一起被上修」</span></h2>
      <div id="revNeutral"></div>
    </div>
  </div><!-- /tab-revision -->

  <div id="tab-news" class="tab-view" hidden>
    <div class="panel">
      <h2>📰 事件资讯<span>低估池 Top10 个股的公告与新闻 · 事件驱动补充估值研究</span></h2>
      <div class="guide" id="newsGuide"></div>
      <div id="newsList"></div>
    </div>
  </div>
</div>

<div class="drawer" id="drawer">
  <div class="d-head">
    <div class="d-title">🆚 多选对比（<span id="drawerCount">0</span>/5）<span style="color:var(--sub);font-weight:400;font-size:12px">勾选表格行即可加入</span></div>
    <button class="d-close" onclick="clearSel()">清空对比</button>
  </div>
  <div class="d-body" id="drawerBody"></div>
</div>

<div class="modal-mask" id="modalMask" onclick="if(event.target===this)closeModal()">
  <div class="modal" id="modalBox">
    <div class="m-head">
      <div>
        <div class="m-title" id="modalTitle"></div>
        <div class="m-sub" id="modalSub"></div>
      </div>
      <button class="m-x" onclick="closeModal()">✕</button>
    </div>
    <div class="m-body" id="modalBody"></div>
    <div class="m-foot" id="modalFoot"></div>
  </div>
</div>

<div id="tip"></div>

<script>
window.__DATA__ = __PAYLOAD__;

(function () {
  var D = window.__DATA__;
  // 主题色快照（A2）：SVG/CSS 可直接用 var(--*)，但 canvas 取不到 CSS 变量，
  // 用 getComputedStyle 取一次当前主题的实际色值（换主题需重开页面，与 URL 参数方案一致）。
  var THEME = (function () {
    var cs = getComputedStyle(document.documentElement);
    function gv(n, fb) { var v = cs.getPropertyValue(n).trim(); return v || fb; }
    return {
      green: gv("--green", "#35c97f"), red: gv("--red", "#ff5b62"), amber: gv("--amber", "#ffc857"),
      blue: gv("--blue", "#4da3ff"), purple: gv("--purple", "#b48eff"), na: gv("--na", "#6e7d94"),
      text: gv("--text", "#e7ecf5"), star: gv("--star", "#dfe9ff"),
      light: document.documentElement.getAttribute("data-mode") === "light"
    };
  })();

  var __pool = D.pool || [];
  var fmt = {
    num: function (v, d) { return v == null ? "—" : (d != null ? v.toFixed(d) : String(v)); },
    yi: function (v) { return v == null ? "—" : v >= 10000 ? (v/10000).toFixed(1)+"万亿" : v.toFixed(0)+"亿"; },
    pct: function (v) { return v == null ? "—" : (v>0?"+":"")+v.toFixed(2)+"%"; }
  };

  // 图表宽度按容器实测（v6）：viewBox 与实际像素 1:1，避免 width:100% 把整图等比放大。
  // 旧实现固定 viewBox 430/200 + width:100%，1440 宽屏下放大 2~3 倍，字号和线宽全失真。
  function chartW(el, fallback) {
    var w = el ? el.clientWidth : 0;
    if (!w || w < 240) w = (el && el.parentNode && el.parentNode.clientWidth) || 0;
    return w >= 240 ? Math.round(w) : (fallback || 430);
  }

  var gen = D.generated || {};
  var genStr = gen.date ? gen.date + " " + (gen.time||"") : "—";
  document.getElementById("genBadge").textContent = "数据时间 " + genStr;
  var meta = D.meta || {};
  // 粗筛列口径：净利同比 / ROE 取自「最新已披露报告期」，Q1 与 H1 的同比口径不同，
  // 因此这两个列头必须带上报告期标签，否则读者会把不同口径的数字直接横截面比较。
  var __rpShort = meta.report_period_short || "";
  var __rpBasis = meta.report_basis || "";
  var __rpTag = __rpShort
    ? '<span class="th-rp" title="该列取自 \u300c' + __rpShort + '\u300d（' + __rpBasis +
      '\uff09。不同报告期的同比口径不同，跨期并排比较无效。">' + __rpShort + '</span>'
    : "";
  var modeBadge = document.getElementById("modeBadge");
  if (meta.cache_mode) {
    modeBadge.style.display = "";
    modeBadge.textContent = "⚠️ 缓存数据 " + (meta.cache_date || "");
    modeBadge.style.borderColor = "rgba(255,180,84,.5)";
    modeBadge.style.color = "var(--amber)";
  } else if (meta.degraded) {
    modeBadge.style.display = "";
    modeBadge.textContent = "⚠️ 数据源降级（财务筛选简化）";
    modeBadge.style.borderColor = "rgba(255,180,84,.5)";
    modeBadge.style.color = "var(--amber)";
  }
  var srcLine = "生成时间：" + genStr + " · 数据源：东财业绩报表 / 腾讯行情 / 同花顺一致预期";
  if (meta.health) {
    var parts = [];
    Object.keys(meta.health).forEach(function(k){ parts.push(k + ":" + meta.health[k]); });
    if (parts.length) srcLine += " | " + parts.join(" · ");
  }
  document.getElementById("footGen").textContent = srcLine;

  // ── 数据视图 ──
  // 低估名单口径：分位数（PEG 最低 q 比例）而非 PEG<1 硬阈值。
  // 理由：本池 PEG<1 的占比常年接近 60%，"是否<1"没有区分度；分位数只取相对最低的一批。
  // PEG<1 仍然保留，但只作为展示标签（__okHard），不再作为选池依据。
  var __quant = (D.meta && D.meta.quantile) || {q:0.20, threshold:null, n_valid:0, n_selected:0};
  var __qLabel = Math.round((__quant.q || 0.2) * 100) + "%";
  var __valid = __pool.filter(function(r){ return r.data_ok; });
  var __ok = (__quant.threshold != null)
    ? __pool.filter(function(r){ return r.peg != null && r.peg <= __quant.threshold; })
    : __pool.filter(function(r){ return r.peg != null && r.peg < 1; });
  var __okHard = __pool.filter(function(r){ return r.peg != null && r.peg < 1; });
  var __mid = __pool.filter(function(r){ return r.peg != null && r.peg >= 1 && r.peg <= 1.5; });
  var __hi = __pool.filter(function(r){ return r.peg != null && r.peg > 1.5; });
  var __noData = __pool.filter(function(r){ return r.peg == null; });
  var okRatio = __pool.length ? (__okHard.length/__pool.length*100) : 0;
  var peFwdAvg = __valid.length ? __valid.reduce(function(s,r){return s+(r.pe_fwd||0);},0)/__valid.length : null;
  var gAvg = __valid.length ? __valid.reduce(function(s,r){return s+(r.g_pct||0);},0)/__valid.length : null;
  var cagrList = __valid.map(function(r){return r.cagr_fwd2y_pct;}).filter(function(v){return v!=null;});
  var cagrAvg = cagrList.length ? cagrList.reduce(function(a,b){return a+b;},0)/cagrList.length : null;
  var okPegs = __ok.map(function(r){return r.peg;}).sort(function(a,b){return a-b;});
  var okMed = okPegs.length ? okPegs[Math.floor(okPegs.length/2)] : null;

  // ── 多口径 PEG（三个分母：一年G / 未来2年CAGR / 保守取更慢者）──
  function pegTriple(r) {
    var t = [];
    if (r.peg_1y   != null) t.push({k:"1年G", v:r.peg_1y});
    if (r.peg_cagr != null) t.push({k:"未来2年CAGR", v:r.peg_cagr});
    if (r.peg_cons != null) t.push({k:"保守", v:r.peg_cons});
    return t;
  }
  function consistencyTag(r) {
    if (r.peg_consistent == null || r.rank_spread == null)
      return '<span class="muted" title="三口径未齐全，无法比较">—</span>';
    return r.peg_consistent
      ? '<span class="tag-ok" title="三口径排名离散度 '+r.rank_spread+'，在容差内">一致</span>'
      : '<span class="tag-warn" title="三口径排名离散度 '+r.rank_spread+'，超出容差">分歧</span>';
  }
  var __pm = (D.meta && D.meta.peg_metrics) || {};
  var __neu = (D.meta && D.meta.neutral) || {};
  var __pmLine = "";
  if (__pm.n_triple) {
    __pmLine = "三口径均有值 " + __pm.n_triple + " 只 · 秩相关(PEG_1y vs PEG_cagr) " + __pm.spearman_1y_cagr +
               " · 口径一致 " + __pm.consistent_n + " 只（" + __pm.consistent_pct + "%）";
    if (__neu.overlap) {
      __pmLine += " · 原始榜与行业中性榜重合 " + __neu.overlap.hit_n + "/" + __neu.overlap.k +
                  "（" + __neu.overlap.hit_pct + "%）";
    }
  }

  // ── 全局行业过滤（点行业图 → 全部图表联动）──
  var __indFilter = null;                       // null=全部，否则=行业名
  function indView(arr) {
    return __indFilter ? arr.filter(function(r){ return (r.industry||"未知")===__indFilter; }) : arr;
  }
  function setInd(ind) {
    __indFilter = ind;
    var bar = document.getElementById("indFilterBar");
    if (ind) { bar.style.display = ""; document.getElementById("indFilterName").textContent = ind; }
    else { bar.style.display = "none"; }
    renderAll();
    document.getElementById("tableInfo").scrollIntoView({behavior:"smooth", block:"center"});
  }
  window.__clearInd = function() { setInd(null); };

  // ── 与面板的联动（只发消息，不拉接口）────────────────────────────
  // 本产物既能被面板 iframe 托管，也能单独双击打开；两种场景的唯一差别是「有没有父页」。
  //   · 有父页 → 把点的股票/行业发出去，由面板的现成入口接管（K 线卡 / 板块卡）；
  //   · 无父页 → postToPanel 返回 false，退回本页原有动作（PEG 明细 / 行业过滤），
  //              不发请求、不报错、不弹「未连接」提示。
  // 报文只有 {type, payload}；payload 只含 code/name 或行业名，不带数据快照。
  // 接收方（valuation 插件）用 event.source/event.origin 双重校验，本页用 "*" 发不影响安全。
  var PANEL_MSG_STOCK = "peg:open-stock";
  var PANEL_MSG_INDUSTRY = "peg:open-sector";
  var PANEL_MSG_CONTEXT = "peg:context-menu";
  function inPanel(){
    try { return !!window.parent && window.parent !== window; } catch (e) { return false; }
  }
  function postToPanel(type, payload){
    if (!inPanel()) return false;
    try { window.parent.postMessage({ type: type, payload: payload }, "*"); return true; } catch (e) { return false; }
  }
  // 打开个股：面板内交给面板开 K 线；单开时执行 fallback（原行为）
  function openStock(r, fallback){
    if (!r) return;
    if (postToPanel(PANEL_MSG_STOCK, { code: String(r.code || ""), name: String(r.name || "") })) return;
    if (typeof fallback === "function") fallback();
  }
  // 打开行业：面板内切板块卡并定位；单开（或按住 Shift/Ctrl）走本页行业过滤
  function openIndustry(name, ev){
    var n = String(name || "").trim();
    if (!n) return;
    var keepLocal = !!(ev && (ev.shiftKey || ev.ctrlKey || ev.metaKey));
    if (!keepLocal && postToPanel(PANEL_MSG_INDUSTRY, { name: n })) return;
    setInd(n);
  }

  // 右键：面板内把目标交给父页，由父页弹它自己的右键菜单（不另建一套菜单）；
  // 单开时不拦事件，保留浏览器原生菜单（复制/检查等仍可用）。
  // 行业元素没有板块代码，右键等同左键（打开板块卡并定位），不伪造 code。
  document.addEventListener("contextmenu", function(e){
    if (!inPanel()) return;
    var t = e.target;
    if (!t || !t.closest) return;
    var node = t.closest("[data-code]");
    if (node) {
      var code = node.getAttribute("data-code") || "";
      if (/^\\d{6}$/.test(code)) {
        e.preventDefault();
        postToPanel(PANEL_MSG_CONTEXT, {
          kind: "stock", code: code, name: node.getAttribute("data-name") || "",
          x: Math.round(e.clientX), y: Math.round(e.clientY)
        });
        return;
      }
    }
    var ind = t.closest("[data-industry]");
    if (ind) {
      e.preventDefault();
      postToPanel(PANEL_MSG_INDUSTRY, { name: ind.getAttribute("data-industry") || "" });
    }
  });
  function renderAll() {
    scatterChart(); donutChart();
    indChart(); indPegChart(); bubbleChart(); riskTable();
    quadChart(); spreadChart(); corridorChart(); coverageChart(); render();
  }

  // ── 行业中性化：PEG 行业百分位（解决跨行业不可比）──
  // 规则：每只股票计算其 PEG 在所属行业内的百分位（0% = 行业内最低估）；
  // 行业有效样本(PEG 非空) < 3 时不计算（样本过少无统计意义，显示「—」）。
  // 百分位 = 行业内 PEG 小于该股的占比，公开口径。
  var indPegMap = {};   // industry -> sorted peg list
  __valid.forEach(function(r){
    var k = r.industry || "未知";
    if (r.peg != null) {
      if (!indPegMap[k]) indPegMap[k] = [];
      indPegMap[k].push(r.peg);
    }
  });
  Object.keys(indPegMap).forEach(function(k){ indPegMap[k].sort(function(a,b){return a-b;}); });
  function indPct(code) {
    var r = __pool.filter(function(x){return x.code===code;})[0];
    if (!r || r.peg == null) return null;
    if (r.ind_pct != null) return r.ind_pct;      // 后端已算（快照库同口径），直接复用
    var list = indPegMap[r.industry || "未知"];
    if (!list || list.length < 3) return null;          // 样本<3 不算（其余显示「—」）
    var less = 0;
    for (var i=0;i<list.length;i++) if (list[i] < r.peg) less++;
    return Math.round(less / list.length * 100);         // 行业内百分位
  }
  var indPctCache = {};
  __pool.forEach(function(r){ indPctCache[r.code] = indPct(r.code); });

  function pegColor(r) {
    if (r.peg == null) return "var(--na)";
    if (r.peg < 1) return "var(--green)";
    if (r.peg <= 1.5) return "var(--amber)";
    return "var(--red)";
  }
  function pegCls(r) { return r.peg==null ? "na" : (r.peg<1?"peg-ok":(r.peg<=1.5?"peg-mid":"peg-bad")); }
  function pegClsOf(v) { return v==null ? "na" : (v<1?"peg-ok":(v<=1.5?"peg-mid":"peg-bad")); }

  // ── 六维打分（score 插件的全 A 口径产物，生成时已挂到每只股票上）──
  // 只做展示：不参与 PEG 排序、不参与低估名单筛选；不可用一律「—」。
  var __score = (D.meta && D.meta.score) || {};
  function scoreCell(r){
    if (r.score_total == null) return '<td class="na" title="六维打分与本期不在同一口径（见卡头说明），显示「—」">—</td>';
    return '<td title="六维加权总分（0-100），全 A 横截面百分位加权；不参与 PEG 排序与低估名单筛选">' + r.score_total.toFixed(1) + '</td>';
  }
  function gradeCell(r){
    if (!r.score_grade) return '<td class="na" title="评级不可用">—</td>';
    var uni = __score.universe ? ("全 A " + __score.universe + " 只") : "全 A";
    return '<td title="全 A 口径评级（' + esc(r.score_grade) + '）：按' + esc(String(uni)) +
           '的分数分布分档，不是本池内排名">' + esc(r.score_grade) + '</td>';
  }

  // 卡头徽标 + 口径说明：两份产物各带 asof，差 > 1 个交易日就明写差几天，不静默补齐
  function renderScoreBits(){
    var sc = __score || {};
    var badge = document.getElementById("scoreBadge");
    var note = document.getElementById("scoreNote");
    var gap = (sc.gap_days == null) ? null : Math.abs(sc.gap_days);
    if (badge) {
      badge.style.display = "";
      if (sc.ok) {
        badge.textContent = "六维打分 " + (sc.asof || "") + "（全 A 口径" + (gap ? " · 与本期差 " + gap + " 日" : "") + "）";
      } else {
        badge.textContent = "六维打分：—" + (gap && gap > 1 ? "（与本期差 " + gap + " 个交易日）" : "");
        badge.style.borderColor = "rgba(255,180,84,.5)";
        badge.style.color = "var(--amber)";
      }
    }
    if (!note) return;
    var W = sc.weights || {};
    var LAB = {fund:"资金", sector:"板块", trend:"趋势", volprice:"量价", value:"估值", quality:"质量"};
    var wTxt = ["fund","sector","trend","volprice","value","quality"]
      .filter(function(k){ return W[k] != null; })
      .map(function(k){ return LAB[k] + Math.round(W[k]*100); }).join("/");
    var cut = sc.cutoffs || [];
    var cutTxt = cut.length >= 4 ? ("S≥" + cut[0] + " · A≥" + cut[1] + " · B≥" + cut[2] + " · C≥" + cut[3]) : "";
    var head = "六维打分（" + (wTxt || "资金/板块/趋势/量价/估值/质量") + "）由 score 插件生成，口径是<b>" +
      (sc.universe ? ("全 A " + esc(String(sc.universe)) + " 只") : "全 A 口径") +
      "</b>一起排横截面百分位再分档" + (cutTxt ? "（" + esc(cutTxt) + "）" : "") +
      "，<b>不是本池内排名</b>——两个名次的分布不同，不能横着比。";
    var diff = "打分与 PEG <b>不是同一个口径</b>：打分的「估值」维是 PE-TTM 与 PB 的横截面百分位（贵不贵），" +
      "PEG 是前向PE ÷ 预期增速（成长是否已被定价），两者<b>互不验证</b>；分数不参与 PEG 排序，也不参与低估名单筛选。";
    var state = sc.ok
      ? ("本期 asof：打分 " + esc(String(sc.asof || "—")) + " / PEG 数据 " + esc(String(sc.peg_asof || "—")) +
         (gap ? "（差 " + gap + " 个交易日，在 ±1 日内）" : "") + "；匹配 " + (sc.n_matched || 0) + "/" + (sc.n_pool || 0) + " 只。")
      : ("<b>本期分数不可用：</b>" + esc(String(sc.reason || "打分产物缺失")) + "。所有打分列显示「—」，PEG 数据不受影响。");
    note.innerHTML = head + "<br>" + diff + "<br>" + state;
    note.style.display = "";
    var sBox = document.getElementById("scoreNoteBox");
    var sSum = document.getElementById("scoreNoteSum");
    if (sBox) {
      sBox.style.display = "";
      var abnormal = !sc.ok || (gap != null && gap > 1);
      var sSumEl = sBox.querySelector("summary");
      if (sSumEl) sSumEl.textContent = "ⓘ 六维打分 " + (sc.asof || "—") + "（全 A 口径" + (gap ? " · 差 " + gap + " 日" : "") + "）· 匹配 " + (sc.n_matched || 0) + "/" + (sc.n_pool || 0) + " 只 ▾";
      if (abnormal) sBox.open = true;   // 打分异常/跨期过大：自动展开提醒
    }
  }

  // ── 弹框 + tooltip ──
  // tooltip：内容变了才写 innerHTML，尺寸只在内容变化时测一次；位置用 transform，指针移动合并到每帧一次。
  // 旧实现每次 mousemove 都 innerHTML 重建 + getBoundingClientRect 强制布局，悬停密集散点时是主要卡顿源。
  var tip = document.getElementById("tip");
  var tipW = 0, tipH = 0, tipHTML = "", tipVisible = false, tipLastX = 0, tipLastY = 0, tipRaf = 0;
  function placeTip(x, y) {
    var px = x + 14, py = y + 16;
    if (px + tipW > window.innerWidth - 8) px = x - tipW - 12;
    if (py + tipH > window.innerHeight - 8) py = y - tipH - 12;
    if (px === tipLastX && py === tipLastY) return;
    tipLastX = px; tipLastY = py;
    tip.style.transform = "translate3d(" + px + "px," + py + "px,0)";
  }
  function flushTip() { tipRaf = 0; placeTip(tipQueueX, tipQueueY); }
  var tipQueueX = 0, tipQueueY = 0;
  function showTip(x, y, html) {
    if (html !== tipHTML) {
      tip.innerHTML = html; tipHTML = html;
      tip.style.display = "block"; tipVisible = true;
      var r = tip.getBoundingClientRect();
      tipW = r.width; tipH = r.height; tipLastX = -1; tipLastY = -1;
    } else if (!tipVisible) {
      tip.style.display = "block"; tipVisible = true;
    }
    tipQueueX = x; tipQueueY = y;
    if (!tipRaf) tipRaf = requestAnimationFrame(flushTip);
  }
  function hideTip() { tip.style.display = "none"; tipVisible = false; tipHTML = ""; }
  function moveTip(x, y) {
    if (!tipVisible || typeof x !== "number" || typeof y !== "number") return;
    tipQueueX = x; tipQueueY = y;
    if (!tipRaf) tipRaf = requestAnimationFrame(flushTip);
  }
  // SVG 根节点上的 mousemove 只给到事件对象，这里解出坐标。
  // 旧写法 `window.__tipMove = moveTip` 把 event 当成 x 传进 moveTip，坐标恒为 NaN，
  // tooltip 向来只靠点上自己的 handler 定位。
  window.__tipMove = function(e) {
    if (e && typeof e.clientX === "number") moveTip(e.clientX, e.clientY);
  };
  window.__tipHide = hideTip;

  // 弹窗开关必须挂到 window（HTML 内联 onclick 是全局作用域调用，IIFE 闭包内函数无法访问）
  window.openModal = function() {
    document.getElementById("modalMask").classList.add("show");
    document.body.style.overflow = "hidden";
  };
  window.closeModal = function() {
    document.getElementById("modalMask").classList.remove("show");
    document.body.style.overflow = "";
  };
  function openModal() { window.openModal(); }
  function closeModal() { window.closeModal(); }
  document.addEventListener("keydown", function(e) { if (e.key === "Escape") closeModal(); });

  var detailCols = [
    {k:"rank", t:"#", l:true},
    {k:"code", t:"代码", l:true},
    {k:"name", t:"名称", l:true},
    {k:"industry", t:"行业", l:true},
    {k:"price", t:"现价"},
    {k:"pe_fwd", t:"前向PE"},
    {k:"g_pct", t:"增速G%"},
    {k:"cagr_fwd2y_pct", t:"未来2年CAGR%"},
    {k:"peg", t:"PEG(1年G)"},
    {k:"peg_cagr", t:"PEG(CAGR)"},
    {k:"peg_cons", t:"PEG(保守)", l:true},
    {k:"consistent", t:"口径一致性", l:true},
    {k:"mcap_yi", t:"市值"},
    {k:"score_total", t:"六维总分", noSort:true},
    {k:"score_grade", t:"评级", noSort:true}
  ];
  function stockTableHTML(list, opt) {
    opt = opt || {};
    var head = detailCols.map(function(c){ return '<th class="'+(c.l?"l":"")+'">'+c.t+'</th>'; }).join("");
    if (!list.length) return '<div class="empty">⚠️ 当前无数据</div>';
    var rows = list.slice(0, opt.limit || 200).map(function(r, i) {
      return '<tr data-code="'+r.code+'" data-name="'+esc(r.name)+'">' +
        '<td class="l"><span class="rank '+(r.peg!=null&&r.peg<1?"top":"")+'">'+(i+1)+'</span></td>' +
        '<td class="l">'+r.code+'</td>' +
        '<td class="l"><b class="nm-link">'+r.name+'</b></td>' +
        '<td class="l muted">'+(r.industry||"—")+'</td>' +
        '<td>'+fmt.num(r.price,2)+'</td>' +
        '<td>'+fmt.num(r.pe_fwd,1)+'</td>' +
        '<td>'+(r.g_pct==null?"—":r.g_pct.toFixed(1)+"%")+'</td>' +
        '<td>'+(r.cagr_fwd2y_pct==null?"—":r.cagr_fwd2y_pct.toFixed(1)+"%")+'</td>' +
        '<td class="'+pegCls(r)+'">'+fmt.num(r.peg,2)+'</td>' +
        '<td class="'+(r.peg_cagr==null?"na":(r.peg_cagr<1?"peg-ok":(r.peg_cagr<=1.5?"peg-mid":"peg-bad")))+'">'+fmt.num(r.peg_cagr,2)+'</td>' +
        '<td class="'+(r.peg_cons==null?"na":(r.peg_cons<1?"peg-ok":(r.peg_cons<=1.5?"peg-mid":"peg-bad")))+'">'+fmt.num(r.peg_cons,2)+'</td>' +
        '<td class="l">'+consistencyTag(r)+'</td>' +
        '<td>'+fmt.yi(r.mcap_yi)+'</td>'+
        scoreCell(r) + gradeCell(r) + '</tr>';
    }).join("");
    return '<div style="max-height:52vh;overflow:auto;border:1px solid var(--border);border-radius:10px"><table style="min-width:680px"><thead><tr>'+head+'</tr></thead><tbody>'+rows+'</tbody></table></div>' +
      (list.length > (opt.limit||200) ? '<div class="detail-note">仅显示前 '+(opt.limit||200)+' 条，共 '+list.length+' 条</div>' : '');
  }
  function openDetail(title, sub, html, foot) {
    document.getElementById("modalTitle").textContent = title;
    document.getElementById("modalSub").textContent = sub || "";
    document.getElementById("modalBody").innerHTML = html;
    document.getElementById("modalFoot").textContent = foot || "数据来自公开接口 · 仅作估值研究，不构成投资建议";
    openModal();
  }

  // PEG 计算明细（透明化：公式 + 全部字段出处 + 多口径并列）
  function showCalc(r) {
    var fwd = r.pe_fwd==null ? "—" : r.pe_fwd.toFixed(1)+"x";
    var g = r.g_pct==null ? "—" : r.g_pct.toFixed(1)+"%";
    var cagr = r.cagr_fwd2y_pct==null ? "—" : r.cagr_fwd2y_pct.toFixed(1)+"%";
    var peg = r.peg==null ? "—" : r.peg.toFixed(2);
    var warn = r.analyst_count!=null && r.analyst_count<=2 ? ' <span class="warn-ic" title="机构数过少，预测可靠性低">⚠️</span>' : "";
    function cell(k, v, color, note) {
      return '<div class="calc-cell"><div class="k">'+k+'</div><div class="v"'+
        (color?' style="color:'+color+'"':'')+'>'+v+'</div>'+
        (note?'<div class="muted" style="font-size:11px;margin-top:2px">'+note+'</div>':'')+'</div>';
    }
    var trip = pegTriple(r);
    var tripHTML = trip.length
      ? trip.map(function(t){
          var v = fmt.num(t.v,2);
          var c = t.v<1 ? "var(--green)" : (t.v<=1.5 ? "var(--amber)" : "var(--red)");
          return cell("PEG · "+t.k, v, c, t.k==="保守" ? "分母取更慢的增速" : "");
        }).join("")
      : '<div class="muted">三口径数据不齐全（缺 CAGR 或增速），无法并列</div>';
    var html =
      '<div class="formula">PEG = 前向PE &divide; (增速 &times; 100) &nbsp;|&nbsp; 三个口径只在<b>分母</b>上不同</div>' +
      '<div class="calc-grid">' +
        cell("现价（腾讯实时）", fmt.num(r.price,2)) +
        cell("今年一致预期EPS（均值）", fmt.num(r.eps_cur,2)) +
        cell("预测区间（最小~最大）", fmt.num(r.eps_min,2)+" ~ "+fmt.num(r.eps_max,2)) +
        cell("预测机构数", fmt.num(r.analyst_count,0)+warn) +
        cell("前向PE = 现价&divide;EPS", fwd) +
        cell("明年EPS增速 G", g, "var(--cyan)", "单年增速，受一年预测摆动影响") +
        cell("未来2年复合增速 CAGR", cagr, null, "(第t+2年EPS&divide;今年EPS)^&frac12;−1") +
      '</div>' +
      '<div class="formula" style="margin-top:12px">多口径对比（同一分子，不同分母）</div>' +
      '<div class="calc-grid">'+tripHTML+'</div>' +
      // 六维打分：另一套口径，只并读不参与 PEG 判定
      '<div class="formula" style="margin-top:12px">六维打分（score 插件 · 全 A 口径）</div>' +
      '<div class="calc-grid">' +
        cell("六维总分", r.score_total == null ? "—" : r.score_total.toFixed(1), null, "全 A 横截面百分位加权，0–100") +
        cell("评级", r.score_grade || "—", null, "全 A 分档（非池内排名）；「估值」维≠PEG，互不验证") +
      '</div>' +
      '<div class="muted" style="font-size:12px;margin-top:10px">' +
        '<b>口径一致性：</b>'+consistencyTag(r)+
        (r.rank_spread!=null ? ' 三口径排名离散度 ' + r.rank_spread + '（容差 ' + (__pm.rank_tol||"—") + '）' : '') +
        '。三口径把同一只股票排到相似位置，说明"低估"不是某一口径的偶然；出现分歧时，说明结论依赖分母选哪个增速，应降低置信度。' +
      '</div>' +
      '<div class="muted" style="font-size:11px">字段出处：现价/PE/PB/市值=腾讯财经行情接口；EPS 均值/最小/最大/机构数=同花顺机构一致预期（'+r.code+' 预测年报每股收益表）；' +
      '净利同比/ROE=东财「'+(__rpShort||"—")+'」报告期（口径：'+(__rpBasis||"—")+'）——不同报告期的同比口径不同，跨期并排比较无效。PEG&lt;1 表示成长性未充分定价，1~1.5 合理，&gt;1.5 偏贵（阈值仅作展示分档，不作为选池依据）。' +
      (r.peg==null?'<br>该股因「增速≤0」或「无机构覆盖」无法计算 PEG，显示「—」不做填充。':'') + '</div>';
    openDetail("PEG 计算明细 · "+r.name, r.code+" · 估值研究透明化", html);
  }

  // ── 分析阈值集中管理（作者自定义参数，非接口数据，可调）──
  // 说明：这些阈值是"分析口径"而非数据。PEG<1/1.5 分档是公开惯例（Graham 标准）；
  // 增速预警 10pct、防御溢价 G<8%/PEG≥3 为作者自定义的风险观察阈值，粉丝可按需调整。
  var THRESHOLDS = {
    pegLow: 1,        // PEG<1 低估（公开惯例）
    pegMid: 1.5,      // PEG 1-1.5 合理（公开惯例）
    steep: 10,        // 增速陡峭预警：G-CAGR > 10pct（作者自定义）
    defG: 8,          // 防御溢价：G < 8%（作者自定义）
    defPeg: 3         // 防御溢价：PEG >= 3（作者自定义）
  };

  // ── 增速持续性 + 防御溢价（观察二/一落地）──
  // 增速持续性预警：G(明年增速) - CAGR(未来2年复合) > THRESHOLDS.steep pct → 预测曲线陡峭，PEG 低估含水分
  function growthDiff(r) {
    if (r.g_pct == null || r.cagr_fwd2y_pct == null) return null;
    return r.g_pct - r.cagr_fwd2y_pct;
  }
  var __steepList = __valid.filter(function(r){ var d=growthDiff(r); return d!=null && d>THRESHOLDS.steep; })
                       .sort(function(a,b){ return (growthDiff(b)||0)-(growthDiff(a)||0); });
  var steepCount = __steepList.length;
  // 防御溢价：G < THRESHOLDS.defG 且 PEG >= THRESHOLDS.defPeg（低增速却被给高估值 = 市场为确定性支付溢价）
  var __defList = __valid.filter(function(r){ return r.g_pct!=null && r.g_pct<THRESHOLDS.defG && r.peg!=null && r.peg>=THRESHOLDS.defPeg; })
                     .sort(function(a,b){ return b.peg-a.peg; });
  var defPegAvg = __defList.length ? __defList.reduce(function(s,r){return s+r.peg;},0)/__defList.length : null;

  // ── KPI（C1-C6）：常驻 6 张 + 抽屉 7 张，hint 统一带口径 n，openDetail 全保留 ──
  var __thrTxt = __quant.threshold != null ? __quant.threshold.toFixed(2) : "—";
  var kpiDefs = [
    {label:"候选股池", value: __pool.length, hint:"n=池 · 已剔金融/地产 · 配额", ac:"var(--blue)",
     detail: function(){ openDetail("候选股池明细", "全量 "+__pool.length+" 只（行业配额约束下按营收降序）",
       stockTableHTML(__pool) +
       '<div class="detail-note">池子规则：报告期 '+((D.meta&&D.meta.report_period_short)||"最新报告期")+' 盈利(EPS&gt;0.1) + 归母净利同比正增长 + ROE&gt;3%；'+
       '默认剔除银行/保险/证券/多元金融/房地产（杠杆经营，PEG 适用性有限）；'+
       '单一行业上限 '+((D.meta&&D.meta.industry_quota)||"—")+' 只，避免池子被单一行业垄断。</div>'); }},
    {label:"有效 PEG", value: __valid.length, hint:"n=池 · 机构覆盖可算", ac:"var(--cyan)",
     detail: function(){ openDetail("有效 PEG 标的", __valid.length+" 只（按 PEG 升序）", stockTableHTML(__valid.slice().sort(function(a,b){return (a.peg||0)-(b.peg||0);}))); }},
    {label:"本期低估名单", value: __ok.length, hint:"PEG≤"+__thrTxt+"（动态）· n=有效 "+__quant.n_valid, ac:"var(--green)",
     detail: function(){ openDetail("本期低估名单（分位口径）",
       "PEG ≤ "+__thrTxt+"（最低 "+__qLabel+"，n="+__quant.n_valid+"）· 共 "+__ok.length+" 只",
       '<div class="muted">口径：在 PEG 有效标的中按 PEG 升序取最低 '+__qLabel+'，本期阈值为 <b>PEG ≤ '+__thrTxt+'</b>。'+
       '不用「PEG&lt;1」做选池，是因为本池 PEG&lt;1 的占比常达 60%（本期 '+okRatio.toFixed(1)+'%），阈值不具备区分度，'+
       '真正有信息量的是<b>相对排名</b>而不是绝对分档。</div>' +
       stockTableHTML(__ok.slice().sort(function(a,b){return (a.peg||0)-(b.peg||0);}))); }},
    {label:"口径一致性", value: __pm.n_triple ? (__pm.consistent_n+"/"+__pm.n_triple) : "—", hint:"n=三口径齐全 · 名次差≤"+(__pm.rank_tol||"—"), ac:"var(--cyan)",
     detail: function(){
       var ov = (__neu.overlap) || null;
       var html = '<div class="muted">三口径：PEG_1y（分母=明年增速G）、PEG_cagr（分母=未来2年复合增速）、PEG_保守（分母取两者中更慢的）。'+
         '同一只股票在三个口径下的排名名次差 ≤ 容差 '+(__pm.rank_tol||"—")+'（≈样本的15%）即记为「一致」；'+
         '注意容差不是零：'+(__pm.rank_tol||"—")+' 位 ≈ 名单长度的七成，头部名次互换仍会改变实际选择，所以三口径并列展示。<br><br>'+
         '<b>本期秩相关（Spearman）：</b>PEG_1y vs PEG_cagr = <b>'+(__pm.spearman_1y_cagr||"—")+'</b>，'+
         'PEG_1y vs PEG_保守 = <b>'+(__pm.spearman_1y_cons||"—")+'</b>。'+
         '秩相关高说明整体排序对分母选择不敏感；但榜单<b>头部</b>的名次互换仍会改变实际选择，所以三口径并列展示；容差判据见上方 hint。</div>';
       if (ov) {
         html += '<div class="formula" style="margin-top:12px">原始榜 vs 行业中性榜 重合度</div>'+
           '<div class="muted">绝对 PEG 最低 '+ov.k+' 只，与「行业内 PEG 分位最低 '+ov.k+' 只」只重合 <b>'+ov.hit_n+' 只（'+ov.hit_pct+'%）</b>。'+
           '重合度低意味着：原始榜单有相当一部分是在<b>押低估值行业</b>，而不是在行业内部挑相对便宜的标的。</div>'+
           '<div class="muted" style="font-size:12px;margin-top:8px">仅在原始榜、不在中性榜（'+ov.raw_only.length+' 例）：'+ov.raw_only.join("、")+'<br>'+
           '仅在中性榜、不在原始榜（'+ov.neutral_only.length+' 例）：'+ov.neutral_only.join("、")+'</div>';
       }
       openDetail("多口径一致性检验", "三口径排名 + 行业中性重合度（公开公式统计）", html); }},
    {label:"增速陡峭预警", value: steepCount, hint:"G−2年CAGR>10pct · n=有效", ac:"var(--red)",
     detail: function(){ openDetail("增速持续性预警", steepCount+" 只 · 明年增速显著高于未来2年复合增速，PEG 低估含水分", stockTableHTML(__steepList), "G = 明年一致预期增速；CAGR = (第t+2年EPS/今年)^½−1。差值越大，预测曲线越陡峭、越可能被下修。"); }},
    {label:"名单中位PEG", value: okMed==null?"—":okMed.toFixed(2), hint:"n=名单 · 典型低估水平", ac:"var(--green)",
     detail: function(){ openDetail("低估名单 PEG 中位数", "中位数更能代表名单整体水平", '<div class="muted">本期低估名单（PEG ≤ '+__thrTxt+'，最低 '+__qLabel+'）共 '+__ok.length+' 只，中位 PEG = '+fmt.num(okMed,2)+'。中位数受极端值影响小，比平均值更适合代表「典型低估水平」。</div>' + stockTableHTML(__ok.slice().sort(function(a,b){return (a.peg||0)-(b.peg||0);}))); }}
  ];
  // 抽屉 7 张（C1）：非常驻指标，hint 带分母口径；「平均前向PE」加防误读标注（P2-5）
  var kpiMoreDefs = [
    {label:"PEG<1 占比", value: okRatio.toFixed(1)+"%", hint:""+__okHard.length+"/"+__pool.length+" · n=池 · 展示标签不选池", ac:"var(--purple)",
     detail: function(){
       var total = __pool.length || 1;
       function barRow(name, n, color){
         var p = (n/total*100);
         return '<div class="stat-row" style="display:flex;align-items:center;gap:12px;padding:9px 4px;border-bottom:1px dashed var(--row-line);font-size:13px"><span style="width:96px;color:var(--sub);flex-shrink:0">'+name+'</span><span style="flex:1;height:10px;border-radius:6px;background:var(--panel2);overflow:hidden;border:1px solid var(--border)"><i style="display:block;height:100%;width:'+p+'%;border-radius:6px;background:linear-gradient(90deg,'+color+',transparent)"></i></span><span style="width:88px;text-align:right;color:var(--text)">'+n+' 只 · '+p.toFixed(1)+'%</span></div>';
       }
       openDetail("PEG 分层统计", "全量 "+(__okHard.length+__mid.length+__hi.length+__noData.length)+" 只",
         barRow("低估 &lt;1", __okHard.length, "var(--green)") + barRow("合理 1-1.5", __mid.length, "var(--amber)") + barRow("偏贵 &gt;1.5", __hi.length, "var(--red)") + barRow("数据不可用", __noData.length, "var(--na)"),
         "占比 = 该层级数量 ÷ 候选池总量。分档为公开惯例阈值（PEG 1 / 1.5），仅作展示标签。");
     }},
    {label:"平均前向PE", value: peFwdAvg==null?"—":peFwdAvg.toFixed(1)+"x", hint:"均值 · n=有效 · 不可与增速相除", ac:"var(--amber)",
     detail: function(){ openDetail("前向 PE 明细", "有效标的按前向PE升序（均值=跨行业未加权，无决策含义）", stockTableHTML(__valid.slice().sort(function(a,b){return (a.pe_fwd||0)-(b.pe_fwd||0);}))); }},
    {label:"平均预期增速", value: gAvg==null?"—":gAvg.toFixed(1)+"%", hint:"均值 · n=有效", ac:"var(--red)",
     detail: function(){ openDetail("预期增速明细", "有效标的按增速降序 TOP100", stockTableHTML(__valid.slice().sort(function(a,b){return (b.g_pct||0)-(a.g_pct||0);}), {limit:100})); }},
    {label:"平均2年CAGR", value: cagrAvg==null?"—":cagrAvg.toFixed(1)+"%", hint:"均值 · n=有t+2预测 "+cagrList.length+" 只", ac:"var(--cyan)",
     detail: function(){ openDetail("未来2年复合增速明细", "仅统计有 t+2 年预测的标的 · 按 CAGR 降序", stockTableHTML(__valid.filter(function(r){return r.cagr_fwd2y_pct!=null;}).sort(function(a,b){return (b.cagr_fwd2y_pct||0)-(a.cagr_fwd2y_pct||0);}), {limit:100})); }},
    {label:"防御溢价均值", value: defPegAvg==null?"—":defPegAvg.toFixed(1)+"x", hint:"G<8%且PEG≥3 · n="+__defList.length+" 只", ac:"var(--amber)",
     detail: function(){ openDetail("防御溢价监控", "G&lt;8% 且 PEG≥3 的防御资产 · 市场为确定性支付高溢价", stockTableHTML(__defList), "低增速防御资产被给到高估值，反映市场避险情绪。PEG 越高，确定性溢价越极端。"); }},
    {label:"小盘占比", value: (function(){ var n=__pool.filter(function(r){return r.mcap_yi!=null && r.mcap_yi<100;}).length; return (n/__pool.length*100).toFixed(0)+"%"; })(), hint:"<100亿 · n=池 · 覆盖盲区", ac:"var(--blue)",
     detail: function(){ openDetail("数据口径偏差", "池子天然偏大中盘：机构一致预期仅覆盖机构跟踪标的", '<div class="muted">小盘成长股因缺乏机构覆盖无法计算 PEG，不会进入本池子。<b>本工具结论仅适用于「有机构覆盖的股票」</b>，不代表全市场。' +
       '这不是市场真相，是免费数据口径的边界——小盘研究请配合其他工具。</div>', "覆盖偏差说明见「数据覆盖透视」面板"); }},
    {label:"PE历史低位", value: (function(){ var n=__pool.filter(function(r){return r.pe3y_pct!=null && r.pe3y_pct<25;}).length; return n; })(), hint:"只 · PE3Y分位<25% · n=池", ac:"var(--green)",
     detail: function(){ openDetail("PE 历史低位（近3年分位<25%）", "当前 PE(TTM) 处于近3年低位的标的 · 低估证据之一", '<div class="muted">分位 = 近3年日线 peTTM>0 天数中，当前 PE 小于历史值的占比（公开统计口径）。' +
       '<b>注意：这是 PE 历史分位，不是 PEG 分位</b>（历史一致预期免费数据无法获取）。PE 处于历史低位只说明"估值比过去便宜"，不代表"会上涨"。</div>' +
       stockTableHTML(__pool.filter(function(r){return r.pe3y_pct!=null && r.pe3y_pct<25;}).sort(function(a,b){return (a.pe3y_pct||0)-(b.pe3y_pct||0);}))); }}
  ];
  function kpiCardHtml(k) {
    return '<div class="kpi" style="--ac:'+k.ac+'" onclick="window.__openKpi(this)" data-kpi="1">' +
      '<div class="kpi-head"><span class="label">'+k.label+'</span><span class="pulse-dot"></span></div>' +
      '<div class="value">'+k.value+'</div>' +
      '<div class="hint">'+k.hint+'</div>' +
      '<div class="kpi-tip">◈ 点击查看明细 →</div></div>';
  }
  var kpiHtml = "", kpiMoreHtml = "";
  kpiDefs.forEach(function(k){ kpiHtml += kpiCardHtml(k); });
  kpiMoreDefs.forEach(function(k){ kpiMoreHtml += kpiCardHtml(k); });
  document.getElementById("kpis").innerHTML = kpiHtml;
  document.getElementById("kpisMore").innerHTML = kpiMoreHtml;
  // 卡片点击 → 事件委托查 detail（拆 6+7 后索引号不再可靠，改对象引用）
  window.__openKpi = function(el) {
    var box = el.closest(".kpis") ? kpiDefs : kpiMoreDefs;
    var idx = Array.prototype.indexOf.call(el.parentNode.children, el);
    if (box[idx]) box[idx].detail();
  };

  // ── 顶部口径诊断条（多口径一致性 + 行业中性重合度 + 分位阈值）──
  (function () {
    var el = document.getElementById("pmNote");
    if (!el) return;
    if (!__pmLine) { el.style.display = "none"; return; }
    el.innerHTML =
      '<b>本期口径诊断：</b>' + __pmLine +
      '<br><b>低估名单：</b>PEG ≤ ' + __thrTxt + '（最低 ' + __qLabel + '，n=' + __quant.n_valid + '）共 ' + __ok.length + ' 只；' +
      '全池 PEG&lt;1 占 ' + okRatio.toFixed(1) + '%（仅展示标签，不参与选池）。' +
      '<br><b>口径一致性</b>：三口径把同一只股票排到相近位置，说明"低估"不是某一口径的偶然；标为「分歧」的标的，结论取决于分母选哪个增速，应降低置信度。' +
      '<br><b>行业中性重合度</b>：原始榜（绝对 PEG 最低）与中性榜（行业内分位最低）重合越低，说明原始榜越依赖"押低估值行业"，而不是行业内选相对便宜的标的。' +
      '<br><b>池子构成</b>：已剔除金融/地产，单行业配额上限 ' + ((D.meta && D.meta.industry_quota) || "—") + ' 只；排序键为营收规模（机构覆盖概率的代理变量，不是成长性度量）。';
    var pSum = document.getElementById("pmNoteSum");
    if (pSum) {
      var ov = __neu.overlap;
      pSum.textContent = "：三口径一致 " + ((__pm.consistent_n != null) ? __pm.consistent_n + "/" + __pm.n_triple : "—")
        + (ov ? " · 重合度 " + ov.hit_n + "/" + ov.k + "（" + ov.hit_pct + "%）" : "")
        + " · 名单 " + __ok.length + " 只";
    }
  })();

  // ── 主表格（含多选对比 + 透视按钮）──
  var selected = {};
  function updateSelInfo() {
    document.getElementById("selInfo").textContent = Object.keys(selected).length ? "已选 "+Object.keys(selected).length+" 只" : "勾选行可加入对比（最多5只）";
  }
  function updateDrawer() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var keys = Object.keys(selected);
    document.getElementById("drawerCount").textContent = keys.length;
    var d = document.getElementById("drawer");
    if (!keys.length) { d.classList.remove("show"); document.getElementById("drawerBody").innerHTML=""; updateSelInfo(); return; }
    var rows = keys.map(function(k){
      var r = selected[k];
      return '<tr><td class="l"><b>'+r.name+'</b></td><td class="l">'+r.code+'</td><td class="l muted">'+(r.industry||"—")+'</td>' +
        '<td>'+fmt.num(r.price,2)+'</td><td class="'+pegCls(r)+'">'+fmt.num(r.peg,2)+'</td>' +
        '<td>'+fmt.num(r.pe_fwd,1)+'</td><td>'+(r.g_pct==null?"—":r.g_pct.toFixed(1)+"%")+'</td>' +
        '<td>'+(r.cagr_fwd2y_pct==null?"—":r.cagr_fwd2y_pct.toFixed(1)+"%")+'</td>' +
        '<td>'+fmt.num(r.analyst_count,0)+'</td><td>'+fmt.yi(r.mcap_yi)+'</td>' +
        '<td class="l"><button class="btn-lens" onclick="window.__unsel(\\''+r.code+'\\')" title="移除">✕</button></td></tr>';
    }).join("");
    document.getElementById("drawerBody").innerHTML =
      '<div style="overflow-x:auto"><table style="min-width:760px"><thead><tr>' +
      '<th class="l">名称</th><th class="l">代码</th><th class="l">行业</th><th>现价</th><th>PEG</th><th>前向PE</th><th>增速G%</th><th>未来2年CAGR%</th><th>机构数</th><th>市值</th><th></th>' +
      '</tr></thead><tbody>'+rows+'</tbody></table></div>';
    d.classList.add("show");
    updateSelInfo();
  }
  window.__unsel = function(code){ delete selected[code]; updateDrawer(); render(); };
  window.clearSel = function(){ selected = {}; updateDrawer(); render(); };
  function toggleSel(code) {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var r = pool.filter(function(x){return x.code===code;})[0];
    if (!r) return;
    if (selected[code]) { delete selected[code]; }
    else {
      if (Object.keys(selected).length >= 5) { showTip(innerWidth/2-100, 80, '<b>最多对比 5 只</b><br>请先移除已选项'); setTimeout(hideTip, 1600); return; }
      selected[code] = r;
    }
    updateDrawer();
    // 勾选态同步到行（toggleSel 不重绘表格，所以这里直接改 DOM）
    var tr = document.querySelector('#tbody tr[data-code="'+code+'"]');
    if (tr) tr.classList.toggle("is-sel", !!selected[code]);
  }

  var cols = [
    {k:"sel", t:"", l:true, noSort:true},
    {k:"rank", t:"#", l:true, noSort:true},
    {k:"code", t:"代码", l:true},
    {k:"name", t:"名称", l:true},
    {k:"industry", t:"行业", l:true},
    {k:"price", t:"现价"},
    {k:"change_pct", t:"涨跌幅"},
    {k:"peg", t:"PEG(1年G)"},
    {k:"ind_pct", t:"行业分位%"},
    {k:"rank_spread", t:"口径一致性", l:true},
    {k:"pe_ttm", t:"PE(TTM)", adv:true},
    {k:"pe_fwd", t:"前向PE", adv:true},
    {k:"g_pct", t:"预期增速G", adv:true},
    {k:"cagr_fwd2y_pct", t:"未来2年CAGR", adv:true},
    {k:"peg_cagr", t:"PEG(CAGR)", adv:true},
    {k:"peg_cons", t:"PEG(保守)", adv:true},
    {k:"pe3y_pct", t:"PE历史分位%", adv:true},
    {k:"mcap_yi", t:"总市值", adv:true},
    {k:"roe_pct", t:"ROE%", rp:true, adv:true},
    {k:"np_yoy_pct", t:"净利同比%", rp:true, adv:true},
    {k:"spread_pct", t:"预测分歧%", adv:true},
    {k:"analyst_count", t:"机构数", adv:true},
    {k:"eps_cur", t:"今年EPS", adv:true},
    {k:"score_total", t:"六维总分", noSort:true, adv:true},
    {k:"score_grade", t:"评级", noSort:true, adv:true},
    {k:"calc", t:"透视", noSort:true, adv:true}
  ];
  var sortKey = "peg", sortAsc = true;
  function render() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var q = document.getElementById("search").value.trim().toLowerCase();
    var pf = document.getElementById("pegFilter").value;
    var rows = pool.filter(function(r){
      if (q && !(r.code.toLowerCase().indexOf(q)>=0 || r.name.toLowerCase().indexOf(q)>=0 || (r.industry||"").toLowerCase().indexOf(q)>=0)) return false;
      if (pf==="lt1" && !(r.peg!=null && r.peg<1)) return false;
      if (pf==="lt15" && !(r.peg!=null && r.peg>=1 && r.peg<=1.5)) return false;
      if (pf==="gt15" && !(r.peg!=null && r.peg>1.5)) return false;
      if (pf==="na" && r.peg!=null) return false;
      return true;
    });
    rows.sort(function(a,b){
      var av=a[sortKey], bv=b[sortKey];
      if (av==null) return 1; if (bv==null) return -1;
      if (typeof av==="string") return sortAsc?av.localeCompare(bv):bv.localeCompare(av);
      return sortAsc?av-bv:bv-av;
    });
    var th = cols.map(function(c){
      var arrow = c.k===sortKey ? (sortAsc?" ▲":" ▼") : "";
      // noSort 列（打分/透视）不输出 data-k：点击表头不排序，也不影响 PEG 主排序
      var kAttr = c.noSort ? "" : ' data-k="'+c.k+'"';
      return '<th class="'+(c.l?"l":"")+'"'+kAttr+'>'+c.t+(c.rp?__rpTag:"")+arrow+'</th>';
    }).join("");
    document.getElementById("thead").innerHTML = th;
    if (!rows.length) {
      document.getElementById("tbody").innerHTML = '<tr><td colspan="'+cols.length+'" class="empty">⚠️ 数据不可用或无匹配项</td></tr>';
      document.getElementById("tableInfo").textContent = "0 条";
      return;
    }
    var trs = rows.map(function(r,i){
      var rankCls = r.peg!=null && r.peg<1 ? "top" : "";
      var chg = r.change_pct==null ? "na" : (r.change_pct>=0?"up":"down");
      var peTtm = r.pe_ttm;
      var peTtmCell = (peTtm==null) ? '<td class="na">—</td>' : (peTtm<0)
        ? '<td class="neg" title="亏损口径（TTM 净利为负），参考意义弱">'+peTtm.toFixed(1)+'</td>'
        : '<td>'+peTtm.toFixed(1)+'</td>';
      // 行业分位单元格（<25% 行业内低估绿标；样本不足显示「—」）
      function indPctCell(r2) {
        var v = indPctCache[r2.code];
        if (v == null) return '<td class="na" title="行业有效样本<3，不计算分位">—</td>';
        var cls = v < 25 ? "peg-ok" : (v <= 50 ? "" : "na");
        return '<td class="'+cls+'" title="该股 PEG 在所属行业内的百分位（0%=行业内最低估）">'+v+'%</td>';
      }
      // CAGR 单元格：增速陡峭预警（G-CAGR>10 加 ⚠️）
      function cagrCell(r2) {
        if (r2.cagr_fwd2y_pct == null) return '<td class="na">—</td>';
        var d = growthDiff(r2);
        if (d != null && d > 10) {
          return '<td><span class="warn-ic" title="增速持续性预警：明年增速G='+r2.g_pct.toFixed(1)+'% 比未来2年复合CAGR='+r2.cagr_fwd2y_pct.toFixed(1)+'% 高'+d.toFixed(0)+'pct，预测可能过度乐观">⚠️</span>'+
                 r2.cagr_fwd2y_pct.toFixed(1)+'%</td>';
        }
        return '<td>'+r2.cagr_fwd2y_pct.toFixed(1)+'%</td>';
      }
      // PE 近3年历史分位单元格（<25% 绿标=处于历史低位；缺失「—」）
      function pe3yCell(r2) {
        if (r2.pe3y_pct == null) return '<td class="na" title="历史数据不可用">—</td>';
        var cls = r2.pe3y_pct < 25 ? "peg-ok" : (r2.pe3y_pct <= 50 ? "" : "na");
        return '<td class="'+cls+'" title="当前PE(TTM)处于近3年历史分位（0%=历史最低；PE分位≠PEG分位）">'+r2.pe3y_pct+'%</td>';
      }
      // 预测分歧度单元格（(max-min)/mean，公开公式；>40% 红标）
      function spreadCell(r2) {
        if (r2.eps_min==null || r2.eps_max==null || !r2.eps_cur || r2.eps_cur<=0) return '<td class="na">—</td>';
        var sp = (r2.eps_max - r2.eps_min) / r2.eps_cur * 100;
        var cls = sp > 40 ? "peg-bad" : (sp > 20 ? "peg-mid" : "");
        return '<td class="'+cls+'" title="机构预测区间价差 (max-min)/mean：'+sp.toFixed(0)+'%（分歧越大，预测不确定性越高）">'+sp.toFixed(0)+'%</td>';
      }
      var warn = r.analyst_count!=null && r.analyst_count<=2 ? ' <span class="warn-ic" title="机构数≤2，预测可靠性低">⚠️</span>' : "";
      // E1：前 5 列带冻结类 fz0..fz4；E2：进阶列带 col-adv（顺序与 cols 定义严格对应）。
      // 单元格函数（peTtmCell/cagrCell 等）返回的 <td> 用 replace 补 col-adv 类，title/配色逻辑不变。
      var fzArr = ["fz0","fz1","fz2","fz3","fz4"];
      function fzC(i){ return i < 5 ? " fz "+fzArr[i] : ""; }
      function advC(i){ return cols[i] && cols[i].adv ? " col-adv" : ""; }
      function tdC(base, idx, inner){ return '<td class="'+base+fzC(idx)+advC(idx)+'">'+inner+'</td>'; }
      var tds = [
        tdC("l", 0, '<input type="checkbox" class="chk" '+(selected[r.code]?"checked":"")+' onclick="window.__sel(\\''+r.code+'\\')">'),
        tdC("l", 1, '<span class="rank '+rankCls+'">'+(i+1)+'</span>'),
        tdC("l", 2, r.code),
        (function(){ var n=r.name||""; if (/ST|退/.test(n)) return tdC("l", 3, '<b class="nm-link" style="color:var(--red)">'+n+'</b> <span class="warn-ic" title="风险标记：疑似 ST/退市整理股（正常候选池已过滤，此为展示层兜底）">⚠️</span>'); return tdC("l", 3, '<b class="nm-link">'+n+'</b>'); })(),
        tdC("l muted", 4, (r.industry||"—")),
        tdC("", 5, fmt.num(r.price,2)),
        tdC(chg, 6, fmt.pct(r.change_pct)),
        tdC(pegCls(r), 7, fmt.num(r.peg,2)),
        tdC("", 8, (function(){ var h = indPctCell(r); return h.slice(h.indexOf(">")+1, h.lastIndexOf("<")); })()),
        tdC("l", 9, consistencyTag(r)),
        peTtmCell.replace('<td', '<td class="col-adv"', 1),
        '<td class="col-adv">'+fmt.num(r.pe_fwd,1)+'</td>',
        '<td class="col-adv">'+(r.g_pct==null?"—":r.g_pct.toFixed(1)+"%")+'</td>',
        cagrCell(r).replace('<td', '<td class="col-adv"', 1),
        '<td class="col-adv '+pegClsOf(r.peg_cagr)+'">'+fmt.num(r.peg_cagr,2)+'</td>',
        '<td class="col-adv '+pegClsOf(r.peg_cons)+'">'+fmt.num(r.peg_cons,2)+'</td>',
        pe3yCell(r).replace('<td', '<td class="col-adv"', 1),
        '<td class="col-adv">'+fmt.yi(r.mcap_yi)+'</td>',
        '<td class="col-adv">'+fmt.num(r.roe_pct,1)+'</td>',
        '<td class="col-adv">'+(r.np_yoy_pct==null?"—":r.np_yoy_pct.toFixed(0)+"%")+'</td>',
        spreadCell(r).replace('<td', '<td class="col-adv"', 1),
        '<td class="col-adv">'+fmt.num(r.analyst_count,0)+warn+'</td>',
        '<td class="col-adv">'+fmt.num(r.eps_cur,2)+'</td>',
        scoreCell(r).replace('<td', '<td class="col-adv"', 1),
        gradeCell(r).replace('<td', '<td class="col-adv"', 1),
        '<td class="l col-adv"><button class="btn-lens" title="查看 PEG 计算明细" onclick="window.__calc(\\''+r.code+'\\')">🔍</button></td>'
      ].join("");
      return '<tr data-code="'+r.code+'" data-name="'+esc(r.name)+'"'+(selected[r.code]?' class="is-sel"':'')+'>'+tds+'</tr>';
    }).join("");
    document.getElementById("tbody").innerHTML = trs;
    document.getElementById("tableInfo").textContent = rows.length+" / "+pool.length+" 条";
  }
  window.__sel = function(code){ toggleSel(code); };
  window.__calc = function(code){
    // 注意：这里必须用模块级 __pool。旧代码写的是 render() 内部的局部 pool，
    // 在那个作用域里不存在 → 点 🔍 抛 ReferenceError（弹窗打不开）。2026-10-31 修。
    var r = __pool.filter(function(x){return x.code===code;})[0];
    if (r) showCalc(r);
  };
  document.getElementById("thead").addEventListener("click", function(e){
    var k = e.target.getAttribute("data-k");
    if (!k || k==="rank" || k==="sel" || k==="calc") return;
    if (k===sortKey) sortAsc=!sortAsc; else { sortKey=k; sortAsc=true; }
    render();
  });
  // 点击入口只留「股票名」（2026-10-31 主人：点行内任意位置都跳 K 线不合理）。
  // 行内其它区域、checkbox、排序、文本选中全部不受影响。
  document.addEventListener("click", function(e){
    var t = e.target;
    if (!t || !t.closest) return;
    var link = t.closest(".nm-link");
    if (!link) return;
    var tr = link.closest("[data-code]");
    if (!tr) return;
    var code = tr.getAttribute("data-code") || "", r = null;
    for (var i = 0; i < __pool.length; i++) { if (__pool[i].code === code) { r = __pool[i]; break; } }
    if (r) openStock(r, function(){ showCalc(r); });
  });
  document.getElementById("search").addEventListener("input", function () {
    // 防抖：每敲一个字就重排 120 行×24 列的表格会明显掉帧，改为停顿 120ms 后渲染。
    clearTimeout(window.__searchTimer);
    window.__searchTimer = setTimeout(render, 120);
  });
  document.getElementById("pegFilter").addEventListener("change", render);
  updateSelInfo();

  // ── F1：榜单组头挂重合度诊断（原始榜×中性榜并排的关键读数）──
  (function () {
    var el = document.getElementById("overlapDiag");
    if (!el) return;
    if (__neu.overlap) {
      el.textContent = "重合度 " + __neu.overlap.hit_n + "/" + __neu.overlap.k + "（" + __neu.overlap.hit_pct + "%）· 低说明原始榜在押低估值行业";
    } else {
      el.textContent = "本期重合度不可用";
    }
  })();

  // ── F3：风险标记合表（增速陡峭 + 防御溢价，样本个位数画条形浪费空间）──
  // 原 steepChart/defChart 函数保留（detail 弹窗仍可用），表体改走这里。
  function riskTable() {
    var el = document.getElementById("riskTable");
    if (!el) return;
    var row = function(r, kind, why, badge){
      return '<tr data-code="'+r.code+'" data-name="'+esc(r.name)+'">' +
        '<td class="l"><b class="nm-link">'+esc(r.name)+'</b></td>' +
        '<td class="l muted">'+esc(r.industry||"—")+'</td>' +
        '<td class="l"><span class="'+(kind==="steep"?"tag-warn":"tag-ok")+'">'+badge+'</span></td>' +
        '<td class="l muted" title="'+esc(why)+'">'+esc(why)+'</td>' +
        '<td class="'+pegCls(r)+'">'+fmt.num(r.peg,2)+'</td>' +
        '<td><button class="btn-lens" title="查看 PEG 计算明细" onclick="window.__calc(\\''+r.code+'\\')">🔍</button></td></tr>';
    };
    var rows = [];
    __steepList.forEach(function(r){
      var d = growthDiff(r);
      rows.push(row(r, "steep", "G "+(r.g_pct==null?"—":r.g_pct.toFixed(1))+"% 比 2年CAGR "+(r.cagr_fwd2y_pct==null?"—":r.cagr_fwd2y_pct.toFixed(1))+"% 高 "+(d==null?"—":d.toFixed(0))+"pct，预测含水分", "▲ 陡峭 +"+(d==null?"—":d.toFixed(0))+"pct"));
    });
    __defList.forEach(function(r){
      rows.push(row(r, "def", "G "+(r.g_pct==null?"—":r.g_pct.toFixed(1))+"% < 8% 却 PEG "+fmt.num(r.peg,2)+"≥3，确定性溢价极端", "▼ 防御溢价 "+fmt.num(r.peg,2)+"x"));
    });
    if (!rows.length) { el.innerHTML = '<div class="empty">⚠️ 本期无增速陡峭 / 防御溢价标的</div>'; return; }
    el.innerHTML = '<div style="overflow-x:auto"><table><thead><tr>' +
      '<th class="l">名称</th><th class="l">行业</th><th class="l">标记</th><th class="l">原因</th><th>PEG</th><th></th>' +
      '</tr></thead><tbody>'+rows.join("")+'</tbody></table></div>' +
      '<div class="muted" style="margin-top:8px">▲ 增速陡峭 '+__steepList.length+' 只（G−2年CAGR>10pct）· ▼ 防御溢价 '+__defList.length+' 只（G<8% 且 PEG≥3）· 阈值为作者自定义风险参数</div>';
  }

  // ── PE-G 散点象限图 ──
  // ── PE-G 散点象限图（支持 着色模式 + X轴对数 切换）──
  var scColorMode = "peg";   // peg=按PEG区间 | ind=按行业分位
  var scLogAxis = false;     // X轴：线性/对数

  // ── 钉住（2026-10-31）：把感兴趣的几只钉在图上，直接标名称；标签自动避让 ──
  var pinned = {};           // code -> true（2026-11-03 起：单击散点即钉住/取消，无开关）
  function pinTextWidth(t, size) {
    var w = 0, s2 = String(t || "");
    for (var i = 0; i < s2.length; i++) w += (s2.charCodeAt(i) > 255 ? size * 1.08 : size * 0.6);
    return Math.max(18, w) + 6;      // +6：描边 + 标签间距，避免估算偏小导致视觉相撞
  }
  // 避让：每个标签试 10 个候选位置，与已放置标签的矩形不重叠且不出图才采用；
  // 全部冲突就不画（宁缺不乱）。钉住数上限 30，O(n²) 足够。
  function layoutPinLabels(list, W, H) {
    var placed = [];
    var offs = [[9, -4], [9, 12], [-9, -4], [-9, 12], [0, -11], [0, 15], [15, 3], [-15, 3],
                [0, -22], [0, 26], [20, -10], [-20, -10], [20, 18], [-20, 18], [0, -33], [0, 37],
                [26, 2], [-26, 2]];
    list.forEach(function (it) {
      for (var i = 0; i < offs.length; i++) {
        var dx = offs[i][0], dy = offs[i][1];
        var x = dx >= 0 ? it.x + dx : it.x + dx - it.w;
        var y = it.y + dy;
        var box = { x: x - 2, y: y - 11, w: it.w + 4, h: 15 };
        if (box.x < 2 || box.x + box.w > W - 2 || box.y < 2 || box.y + box.h > H - 2) continue;
        var clash = false;
        for (var j = 0; j < placed.length; j++) {
          var p = placed[j];
          if (!(box.x + box.w < p.x || p.x + p.w < box.x || box.y + box.h < p.y || p.y + p.h < box.y)) { clash = true; break; }
        }
        if (!clash) { it.bx = box.x; it.by = y; placed.push(box); return; }
      }
      it.bx = null;
    });
    return list;
  }
  function scatterColor(r) {
    if (scColorMode === "peg") return pegColor(r);
    var v = indPctCache[r.code];
    if (v == null) return "var(--na)";
    if (v < 25) return "var(--green)";
    if (v < 50) return "var(--blue)";
    if (v < 75) return "var(--purple)";
    return "var(--red)";
  }
  function scLegendHTML() {
    if (scColorMode === "peg") {
      return '<span><i style="background:var(--green);color:var(--green)"></i>PEG&lt;1 低估</span>' +
        '<span><i style="background:var(--amber);color:var(--amber)"></i>1-1.5 合理</span>' +
        '<span><i style="background:var(--red);color:var(--red)"></i>&gt;1.5 偏贵</span>' +
        '<span><i style="background:var(--na);color:var(--na)"></i>数据不可用</span>';
    }
    return '<span><i style="background:var(--green);color:var(--green)"></i>行业分位&lt;25%（行业内低估）</span>' +
      '<span><i style="background:var(--blue);color:var(--blue)"></i>25-50%</span>' +
      '<span><i style="background:var(--purple);color:var(--purple)"></i>50-75%</span>' +
      '<span><i style="background:var(--red);color:var(--red)"></i>&gt;75%（行业内偏贵）</span>';
  }
  function scatterChart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var el = document.getElementById("scatterChart");
    var pts = valid.filter(function(r){ return r.pe_fwd!=null && r.pe_fwd>0 && r.pe_fwd<200 && r.g_pct!=null && r.g_pct>-50; });
    if (!pts.length) { el.innerHTML = '<div class="empty">⚠️ 无有效数据</div>'; return; }
    // 轴范围（2026-11-03 主人：切对数轴后不必从 0 起）
    //   上端用 **98% 分位**截断：直接跟最大值走时，一只 115% 增速（或 61x PE）的离群票会把整张图拉长，
    //   其余 95% 全挤左/挤底（实测首格就吃掉 34%）。超出部分贴边画，不丢。
    var gSortedAll = pts.map(function(r){ return r.g_pct; }).sort(function(a,b){ return a-b; });
    var peSortedAll = pts.map(function(r){ return r.pe_fwd; }).sort(function(a,b){ return a-b; });
    function q98(a){ return a[Math.min(a.length - 1, Math.floor(a.length * 0.98))]; }
    var gTop = q98(gSortedAll), peTop = q98(peSortedAll);
    var maxG = Math.max(60, Math.ceil(gTop * 1.02));
    var maxPE = Math.max(30, Math.ceil(peTop * 1.03));   // 原来硬编码 150，数据都在 60 以下时上半张图全空
    var peMin = Math.max(0.1, peSortedAll[0]);           // PE 下沿：对数轴从这起（从 0 起底部同样空一截）
    // 对数轴下界 = 数据下沿（2% 分位）向下取整到 5 的倍数，不低于 -50；线性轴仍从 0 起（0 在那里有意义）。
    var gLo = 0;
    if (scLogAxis && pts.length) {
      var gSorted = pts.map(function(r){ return r.g_pct; }).sort(function(a,b){ return a-b; });
      var gMin = gSorted[0];
      var q02 = gSorted[Math.min(gSorted.length - 1, Math.floor(gSorted.length * 0.02))];
      var base = (q02 - gMin > 20) ? q02 : gMin;   // 单个离群点拉开 > 20 个点时改看 2% 分位
      gLo = Math.max(-90, base);   // 不取整：取整会白白多出一截空白（必须 > -100，1+g/100 才有定义）
      if (gLo >= maxG * 0.8) gLo = 0;      // 数据全挤在高端时，下界别把视野压扁
    }
    var W=chartW(el,880),H=470,padL=56,padB=30,padT=16,padR=22;
    var iw=W-padL-padR, ih=H-padT-padB;
    var lgLo = Math.log10(1 + gLo / 100), lgHi = Math.log10(1 + maxG / 100);
    var lgPeLo = Math.log10(peMin), lgPeHi = Math.log10(maxPE);
    // 2026-11-03：对数一律按**增长率**取（1+g/100）。原写法 1+g 把 120% 当成 121 倍，
    //   且 g 为负时（-10%）1+g 为负 → log10 返回 NaN，负增速的点直接画不出来。
    function logx(g){ return padL + (Math.log10(1 + g / 100) - lgLo) / Math.max(1e-9, lgHi - lgLo) * iw; }
    function px(g){ return scLogAxis ? logx(g) : padL + g/maxG*iw; }
    function py(pe){
      // Y 轴跟随同一个开关：对数模式按下方沿、线性模式仍从 0 起（PE 与增速一样是比值，双对数才是直线）
      if (!scLogAxis) return padT + ih - pe/maxPE*ih;
      return padT + ih - (Math.log10(Math.max(0.1, pe)) - lgPeLo) / Math.max(1e-9, lgPeHi - lgPeLo) * ih;
    }
    // 超范围的点贴边画（max 处），tooltip 仍显示真值（数据不丢，只是坐标截断）
    function sx(g){ return px(Math.min(g, maxG)); }
    function sy(pe){ return py(Math.min(pe, maxPE)); }
    function clampd(r){ return r.g_pct > maxG || r.pe_fwd > maxPE; }
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:520px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()" onclick="window.__scEmpty(event)">';
    // 网格 + 刻度（对数轴不能等距：取固定档位过滤；线性仍 20 一格）
    var pStep = maxPE <= 40 ? 10 : 20;
    var xTicks;
    if (scLogAxis) {
      xTicks = [-40, -20, -10, 0, 5, 10, 20, 30, 50, 80, 100, 120, 150, 200].filter(function(g){ return g >= gLo && g <= maxG; });
    } else {
      xTicks = [];
      for (var gg=0; gg<=maxG; gg+=20) xTicks.push(gg);
    }
    xTicks.forEach(function(gg){
      var x = px(gg);
      s += '<line x1="'+x+'" y1="'+padT+'" x2="'+x+'" y2="'+(padT+ih)+'" stroke="rgba(88,166,255,.06)"/>';
      s += '<text x="'+x+'" y="'+(H-12)+'" font-size="10" fill="var(--na)" text-anchor="middle">'+gg+'%</text>';
    });
    var yTicks;
    if (scLogAxis) {
      yTicks = [2, 3, 5, 8, 10, 15, 20, 25, 30, 40, 50, 60].filter(function(p){ return p >= peMin && p <= maxPE; });
    } else {
      yTicks = [];
      for (var pp=0; pp<=maxPE; pp+=pStep) yTicks.push(pp);
    }
    yTicks.forEach(function(pp){
      var y = py(pp);
      s += '<line x1="'+padL+'" y1="'+y+'" x2="'+(padL+iw)+'" y2="'+y+'" stroke="rgba(88,166,255,.06)"/>';
      s += '<text x="'+(padL-8)+'" y="'+(y+4)+'" font-size="10" fill="var(--na)" text-anchor="end">'+pp+'</text>';
    });
    // PEG=1 参考线（PE = G）：**必须按当前 X 轴采样**。
    //   2026-11-03 主人报：切对数轴后这条线还是两端直连，而对数下 PE=G 在一对上是一条弯线，
    //   直线会把高估一侧盖进低估区（把高估读成低估）。改为 48 段采样 polyline，线性/对数共用一套。
    var gMax1 = Math.min(maxG, maxPE);
    var gStart = scLogAxis ? Math.max(gLo, peMin, 0) : 0;   // 对数轴下界为负时，PEG 线从可见下沿起画
    if (gStart >= gMax1) gStart = 0;
    var segN = 48, pegPts = [];
    for (var ti = 0; ti <= segN; ti++) pegPts.push(gStart + (gMax1 - gStart) * ti / segN);
    var pegD = pegPts.map(function (g, i) { return (i ? 'L' : 'M') + px(g).toFixed(1) + ' ' + py(g).toFixed(1); }).join(' ');
    s += '<path d="' + pegD + '" fill="none" stroke="var(--green)" stroke-opacity="0.5" stroke-width="1.5" stroke-dasharray="5 4"/>';
    var x2 = px(gMax1), y2 = py(gMax1);
    s += '<text x="'+x2+'" y="'+(y2-8)+'" font-size="11" fill="var(--green)" opacity="0.85" text-anchor="end">PEG=1 边界</text>';
    // 四象限名直接写在画布四角（主人 2026-10-31：说明要画在图上，不要底下那行）
    // 坐标：X=增速（向右增）、Y=前向PE（向上增）→ 右下=高增低PE，右上=高增高PE，左下=低增低PE，左上=低增高PE
    // pointer-events:none：标签不挡散点的 hover / 点击
    // 四角象限名（D1，主人拍板直白版 · 2026-10-31）：坐标 X=G向右增、Y=PE向上增，对角线下方=低估区。
    // 判断词只留「低估成长★」一处，其余中性描述；沿用 paint-order 描边防压点 + pointer-events:none 不挡 hover。
    var corner = [
      { x: padL + 8,      y: padT + 14,     t: "低增·还贵",    c: "var(--na)",    a: "start" },
      { x: padL + iw - 8, y: padT + 14,     t: "增长已定价",  c: "var(--amber)", a: "end" },
      { x: padL + 8,      y: padT + ih - 6, t: "双低观察",      c: "var(--sub)",   a: "start" },
      { x: padL + iw - 8, y: padT + ih - 6, t: "低估成长 ★", c: "var(--green)", a: "end" }
    ];
    corner.forEach(function(k){
      s += '<text x="'+k.x+'" y="'+k.y+'" font-size="11.5" font-weight="700" fill="'+k.c+'" opacity="0.9" '+
           'text-anchor="'+k.a+'" pointer-events="none" stroke="var(--pin-stroke)" stroke-width="3" paint-order="stroke">'+k.t+'</text>';
    });
    // 轴标题
    s += '<text x="'+(padL+iw/2)+'" y="'+(H-0)+'" font-size="11" fill="#8fa3bf" text-anchor="middle">一致预期增速 G（%）→'+(scLogAxis?'（对数刻度）':'')+'</text>';
    s += '<text x="16" y="'+(padT+ih/2)+'" font-size="11" fill="#8fa3bf" transform="rotate(-90 16 '+(padT+ih/2)+')">前向 PE →</text>';
    // 散点
    pts.forEach(function(r, idx){
      var r2 = Math.max(3.5, Math.min(13, 2 + Math.sqrt(r.mcap_yi||50)/14));
      var c = scatterColor(r);
      var op = (r.peg==null && scColorMode==="peg") ? 0.45 : 0.85;
      if (clampd(r)) op = Math.min(op, 0.55);      // 贴边点降透明：位置不完全真实，不让人误读
      s += '<circle cx="'+sx(r.g_pct)+'" cy="'+sy(r.pe_fwd)+'" r="'+r2+'" fill="'+c+'" opacity="'+op+'" ' +
           (clampd(r) ? 'stroke="'+c+'" stroke-width="1.2" stroke-dasharray="2 2" ' : '') +
           'data-code="'+r.code+'" data-name="'+esc(r.name)+'" data-clamped="'+(clampd(r)?1:0)+'" onmousemove="window.__scatterTip(event,this,'+idx+')" onclick="window.__scatterClick('+idx+')" style="cursor:pointer">' +
           '</circle>';
    });

    // ── 钉住层：把已钉的几只标上名称（插在散点之后、闭合 svg 之前）──
    // 白环 = 已钉；名称用深色描边压在点上也能读；避让交给 layoutPinLabels。
    var pinItems = [];
    pts.forEach(function(r){
      if (!pinned[r.code]) return;
      pinItems.push({ name: r.name, x: sx(r.g_pct), y: sy(r.pe_fwd), w: pinTextWidth(r.name, 10.5) });
    });
    if (pinItems.length) {
      pinItems.forEach(function(p){
        s += '<circle cx="'+p.x.toFixed(1)+'" cy="'+p.y.toFixed(1)+'" r="7.5" fill="none" stroke="var(--pin-text)" stroke-width="1.4" opacity="0.85" pointer-events="none"/>';
      });
      layoutPinLabels(pinItems, W, H);
      pinItems.forEach(function(p){
        if (p.bx == null) return;
        s += '<text x="'+p.bx.toFixed(1)+'" y="'+p.by.toFixed(1)+'" font-size="10.5" fill="var(--pin-text)" ' +
             'stroke="var(--pin-stroke)" stroke-width="2.6" paint-order="stroke" pointer-events="none">'+esc(p.name)+'</text>';
      });
    }
    s += '</svg>';
    el.innerHTML = s;
    document.getElementById("scLegend").innerHTML = scLegendHTML();
    document.getElementById("scColor").textContent = scColorMode === "peg" ? "🎨 按PEG区间" : "🎨 按行业分位";
    document.getElementById("scColor").classList.toggle("on", scColorMode === "ind");
    document.getElementById("scAxis").textContent = scLogAxis ? "📏 对数" : "📏 线性";
    document.getElementById("scAxis").classList.toggle("on", scLogAxis);
    // 2026-11-03：钉住按钮已删（默认单击=钉住），这里不再维护 chip 文案

    window.__scatterTip = function(e, el2, idx) {
      var r = pts[idx];
      var indTxt = r.industry ? " · "+r.industry : "";
      var indP = indPctCache[r.code];
      showTip(e.clientX, e.clientY,
        '<b>'+r.name+'</b> <span style="color:var(--na)">'+r.code+'</span><br>' +
        '行业：'+(r.industry||"—")+' · 行业分位：'+(indP==null?"—":indP+"%")+'<br>' +
        '前向PE：'+fmt.num(r.pe_fwd,1)+'x · 增速：'+(r.g_pct==null?"—":r.g_pct.toFixed(1)+"%")+'<br>' +
        'PEG：<b style="color:'+pegColor(r)+'">'+fmt.num(r.peg,2)+'</b> · 市值：'+fmt.yi(r.mcap_yi)+'<br>（单击钉住名称 · 右键开 K 线）');
    };
    window.__scatterClick = function(idx) {
      var r = pts[idx];
      // 2026-11-03（主人）：单击散点 = 钉住/取消名称，**不再开 K 线**（开 K 线走右键菜单）；
      //   原来要先点「钉住名称」开关，等于多一步，已删。
      if (pinned[r.code]) {
        delete pinned[r.code];
      } else {
        if (Object.keys(pinned).length >= 30) {
          showTip(window.innerWidth/2 - 80, 90, '<b>钉住已达上限 30 只</b><br>先取消几只再钉');
          setTimeout(hideTip, 1600);
          return;
        }
        pinned[r.code] = true;
      }
      scatterChart();
    };
    window.__tipHide = hideTip;
  }
  window.__scToggle = function(which) {
    if (which === "color") scColorMode = scColorMode === "peg" ? "ind" : "peg";
    if (which === "axis") scLogAxis = !scLogAxis;
    scatterChart();
  };

  // 2026-11-03：钉住开关已删（默认就是单击即钉）
  window.__scEmpty = function(e) {
    var t = e && e.target;
    if (t && t.tagName === "circle") return;          // 点在散点上：交给 __scatterClick
    if (!Object.keys(pinned).length) return;
    pinned = {};
    scatterChart();
  };

  // ── PEG 分布柱状图（修复分桶：非等宽边界）──
  var bins = [ {lo:0, hi:0.5, label:"0-0.5", col:"var(--green)"},
               {lo:0.5, hi:1, label:"0.5-1", col:"var(--green)"},
               {lo:1, hi:1.5, label:"1-1.5", col:"var(--amber)"},
               {lo:1.5, hi:2, label:"1.5-2", col:"var(--amber)"},
               {lo:2, hi:3, label:"2-3", col:"var(--red)"},
               {lo:3, hi:5, label:"3-5", col:"var(--red)"},
               {lo:5, hi:Infinity, label:"≥5", col:"var(--red)"} ];
  function pegDist() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var el = document.getElementById("pegChart");
    var counts = bins.map(function(){ return []; });
    valid.forEach(function(r){
      for (var i=0;i<bins.length;i++) {
        if (r.peg >= bins[i].lo && r.peg < bins[i].hi) { counts[i].push(r); break; }
      }
    });
    var nums = counts.map(function(a){return a.length;});
    var max = Math.max.apply(null, nums.concat([1]));
    var W=chartW(el,430),H=175,padL=34,padB=26,padT=14;
    var iw=W-padL-8, ih=H-padT-padB;
    var bw = iw/bins.length;
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:340px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
    for (var g=0; g<=max; g++) {
      var y = padT + ih - (g/max)*ih;
      s += '<line x1="'+padL+'" y1="'+y+'" x2="'+W+'" y2="'+y+'" stroke="rgba(88,166,255,.08)"/>';
      s += '<text x="'+(padL-5)+'" y="'+(y+4)+'" font-size="9" fill="var(--na)" text-anchor="end">'+g+'</text>';
    }
    counts.forEach(function(arr, i){
      var v = arr.length, bh = v/max*ih;
      var x = padL + i*bw + 2, y = padT+ih-bh;
      s += '<rect x="'+x+'" y="'+y+'" width="'+(bw-4)+'" height="'+Math.max(bh,2)+'" rx="3" fill="'+bins[i].col+'" opacity="0.9" ' +
           'onmousemove="window.__pegTip(event,this,'+i+')" onclick="window.__pegClick('+i+')" style="cursor:pointer">' +
           '</rect>';
      s += '<text x="'+(x+(bw-4)/2)+'" y="'+(y-5)+'" font-size="10" fill="var(--text)" text-anchor="middle" font-weight="700">'+(v?v:"")+'</text>';
    });
    bins.forEach(function(b,i){
      var x = padL + i*bw + bw/2;
      s += '<text x="'+x+'" y="'+(H-9)+'" font-size="9" fill="#8fa3bf" text-anchor="middle">'+b.label+'</text>';
    });
    s += '</svg>';
    el.innerHTML = s;
    window.__pegTip = function(e, el2, i) {
      var arr = counts[i];
      var all = valid.length || 1;
      showTip(e.clientX, e.clientY, '<b>PEG '+bins[i].label+'</b><br>股票数：'+arr.length+' 只<br>占比：'+(arr.length/all*100).toFixed(1)+'%<br>（点击查看个股）');
    };
    window.__pegClick = function(i) {
      var list = counts[i].slice().sort(function(a,b){return a.peg-b.peg;});
      openDetail("PEG "+bins[i].label+" 区间个股", list.length+" 只 · 按 PEG 升序", stockTableHTML(list));
    };
  }

  // ── PEG 分层占比（v6：环形图 → 横向堆叠条）──
  // 主人 2026-10-31：3 段占比不配占一屏。堆叠条 + 数字标签，90px 内说完。
  function donutChart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__okHard), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var el = document.getElementById("donutChart");
    var total = ok.length+mid.length+hi.length;
    if (!total) { el.innerHTML = '<div class="empty">⚠️ 无有效 PEG 样本</div>'; return; }
    var segs = [ {n:ok.length, col:"var(--green)", label:"低估 <1"},
                 {n:mid.length, col:"var(--amber)", label:"合理 1-1.5"},
                 {n:hi.length, col:"var(--red)", label:"偏贵 >1.5"} ];
    var W = chartW(el, 520), H = 84, padL = 4, padR = 4;
    var iw = W - padL - padR;
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" height="'+H+'" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
    // 堆叠条
    var x = padL;
    segs.forEach(function(seg, i){
      var w = Math.max(2, seg.n/total*iw);
      s += '<rect x="'+x.toFixed(1)+'" y="10" width="'+w.toFixed(1)+'" height="22" rx="3" fill="'+seg.col+'" opacity="0.92" ' +
           'onmousemove="window.__donutTip(event,this,'+i+')" onclick="window.__donutClick('+i+')" style="cursor:pointer"></rect>';
      // 段内百分比（够宽才写）
      if (w > 42) s += '<text x="'+(x+w/2).toFixed(1)+'" y="25" font-size="11" font-weight="700" fill="var(--pin-stroke)" text-anchor="middle" pointer-events="none">'+(seg.n/total*100).toFixed(0)+'%</text>';
      x += w;
    });
    // 图例：色点 + 标签 + 只数（横排三组）
    var lx = padL;
    segs.forEach(function(seg, i){
      var txt = seg.label + ' ' + seg.n;
      var wEst = seg.label.length * 11 + 46;
      s += '<circle cx="'+(lx+5)+'" cy="56" r="4.5" fill="'+seg.col+'" opacity="0.9"></circle>';
      s += '<text x="'+(lx+14)+'" y="60" font-size="11.5" fill="var(--text)">'+seg.label+' <tspan fill="'+seg.col+'" font-weight="700">'+seg.n+'</tspan></text>';
      lx += wEst;
    });
    s += '<text x="'+(W-padR)+'" y="60" font-size="10.5" fill="var(--sub)" text-anchor="end">合计 '+total+' 只</text>';
    s += '</svg>';
    el.innerHTML = s;
    var segLists = [
      ok.slice().sort(function(a,b){return a.peg-b.peg;}),
      mid.slice().sort(function(a,b){return a.peg-b.peg;}),
      hi.slice().sort(function(a,b){return a.peg-b.peg;})
    ];
    window.__donutTip = function(e, el2, i) {
      showTip(e.clientX, e.clientY, '<b>'+segs[i].label+'</b><br>'+segs[i].n+' 只 · '+(segs[i].n/total*100).toFixed(1)+'%<br>（点击查看个股）');
    };
    window.__donutClick = function(i) {
      openDetail("PEG "+segs[i].label+" 个股", segLists[i].length+" 只 · 按 PEG 升序", stockTableHTML(segLists[i]));
    };
  }

  // ── 低估 TOP10 ──
  function top10Chart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var el = document.getElementById("top10Chart");
    var list = ok.slice().sort(function(a,b){return a.peg-b.peg;}).slice(0,10);
    if (!list.length) { el.innerHTML = '<div class="empty">⚠️ 本期低估名单为空（PEG 有效样本不足）</div>'; return; }
    var maxLen = list[list.length-1].peg; // 最大的 PEG 作为基准（越小的条越长）
    var W=chartW(el,430),H=list.length*19+16, padL=92;
    var iw=W-padL-42;
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:340px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
    list.forEach(function(r,i){
      var y = 7+i*19;
      var w = Math.max(8, (1 - r.peg/(maxLen*1.05))*iw);
      s += '<text x="'+(padL-8)+'" y="'+(y+12)+'" font-size="11" fill="#8fa3bf" text-anchor="end">'+r.name+'</text>';
      s += '<rect x="'+padL+'" y="'+y+'" width="'+w+'" height="11" rx="3" fill="var(--green)" opacity="0.88" ' +
           'data-code="'+r.code+'" data-name="'+esc(r.name)+'" onmousemove="window.__t10Tip(event,this,'+i+')" onclick="window.__t10Click('+i+')" style="cursor:pointer">' +
           '</rect>';
      s += '<text x="'+(padL+w+6)+'" y="'+(y+12)+'" font-size="11" fill="var(--green)" font-weight="700">'+r.peg.toFixed(2)+'</text>';
    });
    s += '</svg>';
    el.innerHTML = s;
    window.__t10Tip = function(e, el2, i) {
      var r = list[i];
      showTip(e.clientX, e.clientY, '<b>'+r.name+'</b> <span style="color:var(--na)">'+r.code+'</span><br>PEG：'+r.peg.toFixed(2)+' · 前向PE：'+fmt.num(r.pe_fwd,1)+'<br>增速：'+(r.g_pct==null?"—":r.g_pct.toFixed(1)+"%")+' · 市值：'+fmt.yi(r.mcap_yi));
    };
    window.__t10Click = function(i) { openStock(list[i], function(){ showCalc(list[i]); }); };
  }

  // ── 行业中性低估榜（行业分位最低 15，跨行业公平对比）──
  function topNeutralChart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var el = document.getElementById("topNeutralChart");
    var list = valid.filter(function(r){ return indPctCache[r.code] != null; })
                    .sort(function(a,b){ return indPctCache[a.code] - indPctCache[b.code]; })
                    .slice(0,15);
    if (!list.length) { el.innerHTML = '<div class="empty">⚠️ 行业有效样本不足</div>'; return; }
    var maxPct = 50; // 行业分位 50% 为行业内中位，条形长度以 50% 为基准（越短越低估）
    var W=chartW(el,430),H=list.length*19+16, padL=104;
    var iw=W-padL-46;
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:340px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
    list.forEach(function(r,i){
      var y = 7+i*19;
      var pct = indPctCache[r.code];
      var w = Math.max(8, (1 - pct/maxPct)*iw);
      s += '<text x="'+(padL-8)+'" y="'+(y+12)+'" font-size="11" fill="#8fa3bf" text-anchor="end">'+r.name+'</text>';
      s += '<rect x="'+padL+'" y="'+y+'" width="'+w+'" height="11" rx="3" fill="var(--purple)" opacity="0.85" ' +
           'data-code="'+r.code+'" data-name="'+esc(r.name)+'" onmousemove="window.__tnTip(event,this,'+i+')" onclick="window.__tnClick('+i+')" style="cursor:pointer">' +
           '</rect>';
      s += '<text x="'+(padL+w+6)+'" y="'+(y+12)+'" font-size="11" fill="var(--purple)" font-weight="700">'+pct+'%</text>';
    });
    s += '</svg>';
    el.innerHTML = s;
    window.__tnTip = function(e, el2, i) {
      var r = list[i];
      var pct = indPctCache[r.code];
      showTip(e.clientX, e.clientY, '<b>'+r.name+'</b> <span style="color:var(--na)">'+r.code+'</span><br>' +
        '行业：「'+(r.industry||"—")+'」<br>行业分位：'+pct+'%（行业内最低估）<br>PEG：'+fmt.num(r.peg,2)+' · 增速：'+(r.g_pct==null?"—":r.g_pct.toFixed(1)+"%"));
    };
    window.__tnClick = function(i) { openStock(list[i], function(){ showCalc(list[i]); }); };
  }

  // ── 行业低估分布 ──
  function indChart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var cnt = {};
    ok.forEach(function(r){ var k=r.industry||"未知"; cnt[k]=(cnt[k]||0)+1; });
    var arr = Object.keys(cnt).map(function(k){return {k:k, v:cnt[k]};}).sort(function(a,b){return b.v-a.v;}).slice(0,10);
    var el = document.getElementById("indChart");
    if (!arr.length) { el.innerHTML = '<div class="empty">⚠️ 本期低估名单为空（PEG 有效样本不足）</div>'; return; }
    var max = arr[0].v, W=chartW(el,430), H=arr.length*19+16, padL=104;
    var iw=W-padL-18;
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:340px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
    arr.forEach(function(a,i){
      var y = 7+i*19;
      var bw = (a.v/max)*iw;
      var gradId = "ig"+i;
      s += '<defs><linearGradient id="'+gradId+'" x1="0" y1="0" x2="1" y2="0">' +
           '<stop offset="0" stop-color="var(--blue)"/><stop offset="1" stop-color="var(--purple)"/></linearGradient></defs>';
      s += '<text x="'+(padL-8)+'" y="'+(y+12)+'" font-size="11" fill="#8fa3bf" text-anchor="end">'+a.k+'</text>';
      s += '<rect x="'+padL+'" y="'+y+'" width="'+bw+'" height="11" rx="3" fill="url(#'+gradId+')" ' +
           'data-industry="'+esc(a.k)+'" onmousemove="window.__indTip(event,this,'+i+')" onclick="window.__indClick('+i+',event)" style="cursor:pointer">' +
           '</rect>';
      s += '<text x="'+(padL+bw+6)+'" y="'+(y+12)+'" font-size="11" fill="var(--text)" font-weight="700">'+a.v+'</text>';
    });
    s += '</svg>';
    el.innerHTML = s;
    window.__indTip = function(e, el2, idx) {
      var a = arr[idx];
      var denom = ok.length || 1;
      showTip(e.clientX, e.clientY, '<b>'+a.k+'</b><br>低估股：'+a.v+' 只<br>占比：'+(a.v/denom*100).toFixed(1)+'%<br>（面板内点击开板块卡）');
    };
    window.__indClick = function(idx, ev) {
      var a = arr[idx];
      openIndustry(a.k, ev);   // 面板内→板块卡；单开→本页行业过滤
    };
  }

  // ── 行业平均 PEG ──
  function indPegChart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var el = document.getElementById("indPegChart");
    var agg = {};
    valid.forEach(function(r){
      var k = r.industry || "未知";
      if (!agg[k]) agg[k] = {sum:0, n:0};
      agg[k].sum += r.peg; agg[k].n++;
    });
    var arr = Object.keys(agg).map(function(k){return {k:k, avg:agg[k].sum/agg[k].n, n:agg[k].n};})
      .filter(function(a){return a.n>=2;})
      .sort(function(a,b){return a.avg-b.avg;})
      .slice(0,10);
    if (!arr.length) { el.innerHTML = '<div class="empty">⚠️ 有效样本不足</div>'; return; }
    var maxAvg = arr[arr.length-1].avg;
    var W=chartW(el,430),H=arr.length*19+16, padL=104;
    var iw=W-padL-42;
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:340px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
    arr.forEach(function(a,i){
      var y = 7+i*19;
      var w = Math.max(8, a.avg/maxAvg*iw);
      var col = a.avg<1 ? "var(--green)" : (a.avg<=1.5 ? "var(--amber)" : "var(--red)");
      s += '<text x="'+(padL-8)+'" y="'+(y+12)+'" font-size="11" fill="#8fa3bf" text-anchor="end">'+a.k+'</text>';
      s += '<rect x="'+padL+'" y="'+y+'" width="'+w+'" height="11" rx="3" fill="'+col+'" opacity="0.88" ' +
           'data-industry="'+esc(a.k)+'" onmousemove="window.__ipTip(event,this,'+i+')" onclick="window.__ipClick('+i+',event)" style="cursor:pointer">' +
           '</rect>';
      s += '<text x="'+(padL+w+6)+'" y="'+(y+12)+'" font-size="11" fill="'+col+'" font-weight="700">'+a.avg.toFixed(2)+'</text>';
    });
    s += '</svg>';
    el.innerHTML = s;
    window.__ipTip = function(e, el2, idx) {
      var a = arr[idx];
      showTip(e.clientX, e.clientY, '<b>'+a.k+'</b><br>平均 PEG：'+a.avg.toFixed(2)+' · 样本：'+a.n+' 只<br>（面板内点击开板块卡 · Shift 按住则只过滤本页）');
    };
    window.__ipClick = function(idx, ev) {
      var a = arr[idx];
      openIndustry(a.k, ev);   // 面板内→板块卡；单开→本页行业过滤
    };
  }

  // ── 市值 × 增长 气泡 ──
  function bubbleChart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var el = document.getElementById("bubbleChart");
    var pts = valid.filter(function(r){ return r.g_pct!=null && r.mcap_yi!=null && r.g_pct<300; });
    if (!pts.length) { el.innerHTML = '<div class="empty">⚠️ 无有效数据</div>'; return; }
    var maxG = 60, maxMc = 100;
    pts.forEach(function(r){ if (r.g_pct>maxG) maxG=Math.ceil(r.g_pct/10)*10; if (r.mcap_yi>maxMc) maxMc=r.mcap_yi*1.1; });
    var W=chartW(el,430),H=230,padL=56,padB=26,padT=14,padR=16;
    var iw=W-padL-padR, ih=H-padT-padB;
    function px(g){ return padL + Math.log10(1+g)/Math.log10(1+maxG)*iw; }
    function py(mc){ return padT + ih - Math.log10(mc)/Math.log10(maxMc)*ih; }
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:340px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
    for (var g=0; g<=maxG; g+=15) {
      var x = px(g);
      s += '<line x1="'+x+'" y1="'+padT+'" x2="'+x+'" y2="'+(padT+ih)+'" stroke="rgba(88,166,255,.06)"/>';
      s += '<text x="'+x+'" y="'+(H-8)+'" font-size="9" fill="var(--na)" text-anchor="middle">'+g+'%</text>';
    }
    [1,10,100,1000,10000,100000].forEach(function(mc){
      if (mc>maxMc) return;
      var y = py(mc);
      s += '<line x1="'+padL+'" y1="'+y+'" x2="'+(padL+iw)+'" y2="'+y+'" stroke="rgba(88,166,255,.06)"/>';
      s += '<text x="'+(padL-6)+'" y="'+(y+4)+'" font-size="9" fill="var(--na)" text-anchor="end">'+(mc>=10000?(mc/10000).toFixed(0)+"万":mc)+'亿</text>';
    });
    pts.forEach(function(r, idx){
      var r2 = Math.max(3, Math.min(16, 2 + Math.sqrt(r.mcap_yi||50)/10));
      s += '<circle cx="'+px(r.g_pct)+'" cy="'+py(r.mcap_yi)+'" r="'+r2+'" fill="'+pegColor(r)+'" opacity="0.72" ' +
           'data-code="'+r.code+'" data-name="'+esc(r.name)+'" onmousemove="window.__bubTip(event,this,'+idx+')" onclick="window.__bubClick('+idx+')" style="cursor:pointer">' +
           '</circle>';
    });
    s += '<text x="'+(padL+iw/2)+'" y="'+(H-0)+'" font-size="10" fill="#8fa3bf" text-anchor="middle">增速 G（对数）→</text>';
    s += '</svg>';
    el.innerHTML = s;
    window.__bubTip = function(e, el2, idx) {
      var r = pts[idx];
      showTip(e.clientX, e.clientY, '<b>'+r.name+'</b> <span style="color:var(--na)">'+r.code+'</span><br>市值：'+fmt.yi(r.mcap_yi)+' · 增速：'+(r.g_pct==null?"—":r.g_pct.toFixed(1)+"%")+'<br>PEG：<b style="color:'+pegColor(r)+'">'+fmt.num(r.peg,2)+'</b><br>（面板内点击开 K 线 · 单开联动表格）');
    };
    window.__bubClick = function(idx) {
      var r = pts[idx];
      openStock(r, function(){
        document.getElementById("search").value = r.code;
        render();
        document.getElementById("search").scrollIntoView({behavior:"smooth", block:"center"});
      });
    };
  }

  // ── 数据覆盖透视（观察四：口径偏差可视化）──
  function coverageChart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    // 市值分布
    function mcBucket(mc) {
      if (mc == null) return "未知";
      if (mc < 100) return "<100亿";
      if (mc < 500) return "100-500亿";
      if (mc < 2000) return "500-2000亿";
      return ">2000亿";
    }
    var mcMap = {}, mcOrder = ["<100亿", "100-500亿", "500-2000亿", ">2000亿"];
    pool.forEach(function(r){ var k=mcBucket(r.mcap_yi); mcMap[k]=(mcMap[k]||0)+1; });
    var mcArr = mcOrder.filter(function(k){return mcMap[k];}).map(function(k){return {k:k, v:mcMap[k]};});
    // 机构覆盖分布
    function acBucket(n) {
      if (n == null) return "无覆盖";
      if (n <= 3) return "≤3家";
      if (n <= 10) return "4-10家";
      if (n <= 30) return "11-30家";
      return ">30家";
    }
    var acMap = {}, acOrder = ["无覆盖", "≤3家", "4-10家", "11-30家", ">30家"];
    pool.forEach(function(r){ var k=acBucket(r.analyst_count); acMap[k]=(acMap[k]||0)+1; });
    var acArr = acOrder.filter(function(k){return acMap[k];}).map(function(k){return {k:k, v:acMap[k]};});

    function drawBar(el, arr, title, color, tipFmt) {
      var max = Math.max.apply(null, arr.map(function(a){return a.v;}));
      var W=chartW(el,520), H=arr.length*22+34, padL=100;
      var iw=W-padL-44;
      var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:360px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
      s += '<text x="10" y="16" fill="var(--text)" font-size="12" font-weight="700">'+title+'</text>';
      arr.forEach(function(a,i){
        var y = 24+i*22;
        var bw = Math.max(6, a.v/max*iw);
        s += '<text x="'+(padL-8)+'" y="'+(y+13)+'" font-size="11" fill="#8fa3bf" text-anchor="end">'+a.k+'</text>';
        s += '<rect x="'+padL+'" y="'+y+'" width="'+bw+'" height="12" rx="4" fill="'+color+'" opacity="0.85" ' +
             'onmousemove="window.__covTip(event,this,'+i+',\\''+title+'\\')" style="cursor:pointer">' +
             '</rect>';
        s += '<text x="'+(padL+bw+6)+'" y="'+(y+13)+'" font-size="11" fill="var(--text)" font-weight="700">'+a.v+' 只</text>';
      });
      s += '</svg>';
      el.innerHTML = s;
      window.__covTip = function(e, el2, i, t) {
        var a = (t.indexOf("市值")>=0 ? mcArr : acArr)[i];
        showTip(e.clientX, e.clientY, tipFmt(a));
      };
    }
    drawBar(document.getElementById("covMcChart"), mcArr, "候选池市值分布（亿元）", "var(--blue)",
      function(a){ return '<b>市值 '+a.k+'</b><br>'+a.v+' 只 · '+(a.v/pool.length*100).toFixed(0)+'%<br>（小盘仅 '+((mcMap["<100亿"]||0)/pool.length*100).toFixed(0)+'%——机构覆盖盲区）'; });
    drawBar(document.getElementById("covAcChart"), acArr, "候选池机构覆盖分布", "var(--purple)",
      function(a){ return '<b>'+a.k+'</b><br>'+a.v+' 只 · '+(a.v/pool.length*100).toFixed(0)+'%<br>'+(a.k.indexOf("≤3")>=0||a.k==="无覆盖"?'（覆盖极弱，预测可靠性低）':''); });
  }

  // ── 增速持续性预警榜（G-CAGR 差值最大 10 只）──
  function steepChart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var steepList = indView(__steepList);
    var el = document.getElementById("steepChart");
    var list = steepList.slice(0, 10);
    if (!list.length) { el.innerHTML = '<div class="empty">✅ 当前无增速陡峭预警标的</div>'; return; }
    var maxDiff = Math.max.apply(null, list.map(function(r){return growthDiff(r);}));
    var W=chartW(el,430),H=list.length*19+16, padL=104;
    var iw=W-padL-70;
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:340px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
    list.forEach(function(r,i){
      var y = 7+i*19;
      var d = growthDiff(r);
      var w = Math.max(8, d/maxDiff*iw);
      s += '<text x="'+(padL-8)+'" y="'+(y+12)+'" font-size="11" fill="#8fa3bf" text-anchor="end">'+r.name+'</text>';
      s += '<rect x="'+padL+'" y="'+y+'" width="'+w+'" height="11" rx="3" fill="var(--red)" opacity="0.8" ' +
           'onmousemove="window.__stTip(event,this,'+i+')" onclick="window.__stClick('+i+')" style="cursor:pointer">' +
           '</rect>';
      s += '<text x="'+(padL+w+6)+'" y="'+(y+12)+'" font-size="10.5" fill="var(--red)" font-weight="700">+'+d.toFixed(0)+'pct</text>';
    });
    s += '</svg>';
    el.innerHTML = s;
    window.__stTip = function(e, el2, i) {
      var r = list[i];
      var d = growthDiff(r);
      showTip(e.clientX, e.clientY, '<b>'+r.name+'</b> <span style="color:var(--na)">'+r.code+'</span><br>' +
        '明年G：'+r.g_pct.toFixed(1)+'% · 未来2年CAGR：'+r.cagr_fwd2y_pct.toFixed(1)+'%<br>' +
        '差值：<b style="color:var(--red)">+'+d.toFixed(1)+'pct</b>（预测曲线陡峭，可能被下修）<br>PEG：'+fmt.num(r.peg,2));
    };
    window.__stClick = function(i) { openStock(list[i], function(){ showCalc(list[i]); }); };
  }

  // ── 防御溢价监控榜（G<8% 且 PEG≥3，PEG 降序 10 只）──
  function defChart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var defList = indView(__defList);
    var el = document.getElementById("defChart");
    var list = defList.slice(0, 10);
    if (!list.length) { el.innerHTML = '<div class="empty">✅ 当前无防御溢价标的</div>'; return; }
    var maxPeg = list[0].peg;
    var W=chartW(el,430),H=list.length*19+16, padL=104;
    var iw=W-padL-58;
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:340px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
    list.forEach(function(r,i){
      var y = 7+i*19;
      var w = Math.max(8, r.peg/maxPeg*iw);
      s += '<text x="'+(padL-8)+'" y="'+(y+12)+'" font-size="11" fill="#8fa3bf" text-anchor="end">'+r.name+'</text>';
      s += '<rect x="'+padL+'" y="'+y+'" width="'+w+'" height="11" rx="3" fill="var(--amber)" opacity="0.85" ' +
           'onmousemove="window.__dfTip(event,this,'+i+')" onclick="window.__dfClick('+i+')" style="cursor:pointer">' +
           '</rect>';
      s += '<text x="'+(padL+w+6)+'" y="'+(y+12)+'" font-size="10.5" fill="var(--amber)" font-weight="700">'+r.peg.toFixed(2)+'</text>';
    });
    s += '</svg>';
    el.innerHTML = s;
    window.__dfTip = function(e, el2, i) {
      var r = list[i];
      showTip(e.clientX, e.clientY, '<b>'+r.name+'</b> <span style="color:var(--na)">'+r.code+'</span><br>' +
        'PEG：<b style="color:var(--amber)">'+r.peg.toFixed(2)+'</b> · 增速仅 '+r.g_pct.toFixed(1)+'%<br>' +
        '前向PE：'+fmt.num(r.pe_fwd,1)+'x（市场为确定性支付高溢价）');
    };
    window.__dfClick = function(i) { openStock(list[i], function(){ showCalc(list[i]); }); };
  }

  // ── 估值 × 质量 四宫格（中位数分割，公开统计，无自定义阈值）──
  // 左上：低PE+高ROE = 便宜好公司（重点）；右上：高PE+高ROE = 贵好；左下：低PE+低ROE = 便宜差；右下：高PE+低ROE = 贵差
  function quadChart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var el = document.getElementById("quadChart");
    var pts = valid.filter(function(r){ return r.pe_fwd!=null && r.pe_fwd>0 && r.roe_pct!=null; });
    if (!pts.length) { el.innerHTML = '<div class="empty">⚠️ 无有效数据</div>'; return; }
    pts.sort(function(a,b){ return a.pe_fwd - b.pe_fwd; });
    var medPe = pts[Math.floor(pts.length/2)].pe_fwd;                 // PE 中位数
    pts.sort(function(a,b){ return a.roe_pct - b.roe_pct; });
    var medRoe = pts[Math.floor(pts.length/2)].roe_pct;               // ROE 中位数
    var maxPe = pts[pts.length-1].pe_fwd, maxRoe = pts[pts.length-1].roe_pct;
    var W=chartW(el,430),H=250,padL=46,padB=26,padT=14,padR=16;
    var iw=W-padL-padR, ih=H-padT-padB;
    function px(pe){ return padL + pe/maxPe*iw; }
    function py(roe){ return padT + ih - roe/maxRoe*ih; }
    var mx = px(medPe), my = py(medRoe);
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:340px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
    s += '<line x1="'+mx+'" y1="'+padT+'" x2="'+mx+'" y2="'+(padT+ih)+'" stroke="rgba(88,166,255,.4)" stroke-dasharray="4 4"/>';
    s += '<line x1="'+padL+'" y1="'+my+'" x2="'+(padL+iw)+'" y2="'+my+'" stroke="rgba(88,166,255,.4)" stroke-dasharray="4 4"/>';
    s += '<text x="'+(padL+8)+'" y="'+(my-8)+'" font-size="10" fill="var(--green)" font-weight="700">便宜好公司 ★</text>';
    s += '<text x="'+(mx+8)+'" y="'+(my-8)+'" font-size="10" fill="var(--blue)" font-weight="700">贵好公司</text>';
    s += '<text x="'+(padL+8)+'" y="'+(my+20)+'" font-size="10" fill="var(--amber)" font-weight="700">便宜差公司</text>';
    s += '<text x="'+(mx+8)+'" y="'+(my+20)+'" font-size="10" fill="var(--red)" font-weight="700">贵差公司</text>';
    pts.forEach(function(r, idx){
      var r2 = Math.max(3, Math.min(11, 2 + Math.sqrt(r.mcap_yi||50)/18));
      var col;
      if (r.pe_fwd < medPe && r.roe_pct >= medRoe) col = "var(--green)";
      else if (r.pe_fwd < medPe) col = "var(--amber)";
      else if (r.roe_pct >= medRoe) col = "var(--blue)";
      else col = "var(--red)";
      s += '<circle cx="'+px(r.pe_fwd)+'" cy="'+py(r.roe_pct)+'" r="'+r2+'" fill="'+col+'" opacity="0.8" ' +
           'data-code="'+r.code+'" data-name="'+esc(r.name)+'" onmousemove="window.__qdTip(event,this,'+idx+')" onclick="window.__qdClick('+idx+')" style="cursor:pointer">' +
           '</circle>';
    });
    s += '<text x="'+(padL+iw/2)+'" y="'+(H-4)+'" font-size="10" fill="#8fa3bf" text-anchor="middle">前向PE →</text>';
    s += '</svg>';
    el.innerHTML = s;
    window.__qdTip = function(e, el2, idx) {
      var r = pts[idx];
      var q = r.pe_fwd<medPe ? (r.roe_pct>=medRoe?"便宜好公司★":"便宜差公司") : (r.roe_pct>=medRoe?"贵好公司":"贵差公司");
      showTip(e.clientX, e.clientY, '<b>'+r.name+'</b> <span style="color:var(--na)">'+r.code+'</span><br>' +
        '前向PE：'+r.pe_fwd.toFixed(1)+'x · ROE：'+r.roe_pct.toFixed(1)+'%<br>' +
        '象限：<b style="color:'+(q.indexOf("好")>=0?"var(--green)":"var(--amber)")+'">'+q+'</b> · PEG：'+fmt.num(r.peg,2));
    };
    window.__qdClick = function(idx) { openStock(pts[idx], function(){ showCalc(pts[idx]); }); };
  }

  // ── 预测分歧度 TOP（机构预测区间价差，公开公式 (max-min)/mean）──
  function spreadChart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var el = document.getElementById("spreadChart");
    var list = valid.filter(function(r){ return r.eps_min!=null && r.eps_max!=null && r.eps_cur && r.eps_cur>0; })
      .map(function(r){ return {r: r, spread: (r.eps_max - r.eps_min) / r.eps_cur * 100}; })
      .sort(function(a,b){ return b.spread - a.spread; })
      .slice(0,10);
    if (!list.length) { el.innerHTML = '<div class="empty">⚠️ 无预测区间数据</div>'; return; }
    var maxS = list[0].spread;
    var W=chartW(el,430),H=list.length*19+16, padL=104;
    var iw=W-padL-60;
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:340px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
    list.forEach(function(it, i){
      var y = 7+i*19;
      var w = Math.max(8, it.spread/maxS*iw);
      var col = it.spread > 40 ? "var(--red)" : (it.spread > 20 ? "var(--amber)" : "var(--green)");
      s += '<text x="'+(padL-8)+'" y="'+(y+12)+'" font-size="11" fill="#8fa3bf" text-anchor="end">'+it.r.name+'</text>';
      s += '<rect x="'+padL+'" y="'+y+'" width="'+w+'" height="11" rx="3" fill="'+col+'" opacity="0.85" ' +
           'onmousemove="window.__spTip(event,this,'+i+')" onclick="window.__spClick('+i+')" style="cursor:pointer">' +
           '</rect>';
      s += '<text x="'+(padL+w+6)+'" y="'+(y+12)+'" font-size="10.5" fill="'+col+'" font-weight="700">'+it.spread.toFixed(0)+'%</text>';
    });
    s += '</svg>';
    el.innerHTML = s;
    window.__spTip = function(e, el2, i) {
      var it = list[i], r = it.r;
      showTip(e.clientX, e.clientY, '<b>'+r.name+'</b> <span style="color:var(--na)">'+r.code+'</span><br>' +
        '预测区间：EPS '+r.eps_min.toFixed(2)+' ~ '+r.eps_max.toFixed(2)+'（均值 '+r.eps_cur.toFixed(2)+'）<br>' +
        '分歧度：<b style="color:'+(it.spread>40?"var(--red)":(it.spread>20?"var(--amber)":"var(--green)"))+'">'+it.spread.toFixed(1)+'%</b> · 机构 '+r.analyst_count+' 家<br>（分歧越大，预测不确定性越高，PEG 可信度打折）');
    };
    window.__spClick = function(i) { openStock(list[i].r, function(){ showCalc(list[i].r); }); };
  }

  // ── 行业估值走廊（行业 PE 区间带：min~max + 中位 + 个股位置）──
  // 公开统计口径：行业样本(PE_TTM 非空)≥5 才画走廊；个股点 = 该行业池内标的的 PE_TTM 位置
  function corridorChart() {
    var pool = indView(__pool), valid = indView(__valid), ok = indView(__ok), mid = indView(__mid), hi = indView(__hi), noData = indView(__noData);
    var el = document.getElementById("corridorChart");
    var agg = {};
    valid.forEach(function(r){
      if (r.pe_ttm == null || r.pe_ttm <= 0 || r.pe_ttm > 200) return;
      var k = r.industry || "未知";
      if (!agg[k]) agg[k] = [];
      agg[k].push(r);
    });
    var rows = Object.keys(agg).map(function(k){ return {k: k, list: agg[k]}; })
      .filter(function(a){ return a.list.length >= 5; })
      .sort(function(a,b){ return b.list.length - a.list.length; })
      .slice(0, 10);
    if (!rows.length) { el.innerHTML = '<div class="empty">⚠️ 行业样本不足</div>'; return; }
    var allPe = [];
    rows.forEach(function(a){ a.list.forEach(function(r){ allPe.push(r.pe_ttm); }); });
    var maxPe = Math.ceil(Math.max.apply(null, allPe) / 10) * 10;
    var W=chartW(el,430),H=rows.length*22+34,padL=104,padR=16;
    var iw=W-padL-padR;
    function px(pe){ return padL + pe/maxPe*iw; }
    var s = '<svg viewBox="0 0 '+W+' '+H+'" width="100%" style="min-width:340px" onmousemove="window.__tipMove(event)" onmouseleave="window.__tipHide()">';
    // v6：说明文字不再画进画布（会被等比放大成大字），由卡片副标题承载；图内只留最小刻度
    rows.forEach(function(a, i){
      var y = 20 + i*22;
      var pes = a.list.map(function(r){ return r.pe_ttm; });
      pes.sort(function(x,y){ return x-y; });
      var lo = pes[0], hi = pes[pes.length-1], med = pes[Math.floor(pes.length/2)];
      s += '<text x="'+(padL-8)+'" y="'+(y+11)+'" font-size="10.5" fill="#8fa3bf" text-anchor="end">'+a.k+'</text>';
      s += '<line x1="'+px(lo)+'" y1="'+(y+6)+'" x2="'+px(hi)+'" y2="'+(y+6)+'" stroke="var(--blue)" stroke-opacity="0.6" stroke-width="4" stroke-linecap="round" ' +
           'data-industry="'+esc(a.k)+'" onmousemove="window.__crTip(event,this,'+i+')" onclick="window.__crBandClick('+i+',event)" style="cursor:pointer"></line>';
      s += '<rect x="'+(px(med)-3)+'" y="'+(y+2)+'" width="6" height="8" fill="var(--pin-text)" ' +
           'onmousemove="window.__crTip(event,this,'+i+')" style="cursor:default"/>';
      a.list.forEach(function(r, j){
        s += '<circle cx="'+px(r.pe_ttm)+'" cy="'+(y+6)+'" r="3.2" fill="'+(r.peg!=null && r.peg<1 ? "var(--green)" : "var(--purple)")+'" opacity="0.85" ' +
             'data-code="'+r.code+'" data-name="'+esc(r.name)+'" onmousemove="window.__crDotTip(event,this,'+i+','+j+')" onclick="window.__crDotClick('+i+','+j+')" style="cursor:pointer">' +
             '</circle>';
      });
    });
    s += '<text x="'+(padL+iw/2)+'" y="'+(H-4)+'" font-size="10" fill="#8fa3bf" text-anchor="middle">PE(TTM) →</text>';
    s += '</svg>';
    el.innerHTML = s;
    window.__crTip = function(e, el2, i) {
      var a = rows[i];
      var pes = a.list.map(function(r){ return r.pe_ttm; }).sort(function(x,y){ return x-y; });
      var med = pes[Math.floor(pes.length/2)];
      showTip(e.clientX, e.clientY, '<b>'+a.k+'</b><br>样本：'+a.list.length+' 只 · PE区间：'+pes[0].toFixed(1)+' ~ '+pes[pes.length-1].toFixed(1)+'x<br>中位 PE：'+med.toFixed(1)+'x<br>（面板内点击开板块卡 · Shift 按住则只过滤本页）');
    };
    window.__crBandClick = function(i, ev) { openIndustry(rows[i].k, ev); };
    window.__crDotTip = function(e, el2, i, j) {
      var r = rows[i].list[j];
      showTip(e.clientX, e.clientY, '<b>'+r.name+'</b> <span style="color:var(--na)">'+r.code+'</span><br>' +
        'PE(TTM)：'+r.pe_ttm.toFixed(1)+'x · PEG：'+fmt.num(r.peg,2)+'<br>行业：'+r.industry);
    };
    window.__crDotClick = function(i, j) { openStock(rows[i].list[j], function(){ showCalc(rows[i].list[j]); }); };
  }

  // ── 星空粒子背景（静态绘制一次，resize 时重绘）──
  // 原实现用 requestAnimationFrame 每帧 clearRect 全屏 + 重绘 60~150 颗星 + 鼠标视差，
  // 等于常驻一个全屏 60fps 画布，与滚动抢带宽。背景装饰不需要逐帧更新，改为静态后滚动成本归零。
  (function starfield() {
    var cv = document.getElementById("starfield");
    var ctx = cv.getContext("2d");
    function draw() {
      var W = window.innerWidth, H = window.innerHeight;
      cv.width = W; cv.height = H;
      if (THEME.star === "transparent") { ctx.clearRect(0, 0, W, H); return; }   // 浅档不画星空
      var n = Math.min(150, Math.max(60, Math.floor(W*H/16000)));
      ctx.clearRect(0, 0, W, H);
      for (var i=0;i<n;i++) {
        ctx.globalAlpha = 0.25 + Math.random()*0.65;
        ctx.fillStyle = THEME.star;
        ctx.beginPath();
        ctx.arc(Math.random()*W, Math.random()*H, 0.4 + Math.random()*1.5, 0, 6.2832);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
    var rt = 0;
    window.addEventListener("resize", function() { clearTimeout(rt); rt = setTimeout(draw, 180); });
    draw();
  })();

  // ── Tab 切换 + 事件资讯 / 预期修正视图 ──
  function esc(s){ return String(s==null?"":s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;"); }

  window.__switchTab = function(name){
    var tabs = document.querySelectorAll(".tab");
    for (var i=0;i<tabs.length;i++) tabs[i].classList.toggle("on", tabs[i].getAttribute("data-tab")===name);
    var views = document.querySelectorAll(".tab-view");
    for (var j=0;j<views.length;j++) views[j].hidden = views[j].id !== "tab-"+name;
    if (name==="news") newsView();
  };

  /* 市场背景一行（原「市场环境」tab 的口径：四大指数快照 + 全市场涨跌宽度）。
     tab 已按主人口径删除；数字留在这里，因为面板里只有盘中卡的广度880（涨跌家数+涨停跌停），
     没有「指数点位+当日涨跌幅」这一项。只输出事实数字，不再给判词。 */
  function renderMarketLine(){
    var el = document.getElementById("marketLine");
    if (!el) return;
    var m = D.market || {}, idx = m.idx || [], w = m.width;
    var parts = [];
    idx.forEach(function(x){
      var chg = (x.chg == null) ? "—" : ((x.chg >= 0 ? "▲ " : "▼ ") + Math.abs(x.chg).toFixed(2) + "%");
      parts.push(esc(x.name) + " " + (x.price == null ? "—" : x.price.toFixed(2)) + " " + chg);
    });
    if (w && w.n) {
      parts.push("全市场 上涨 " + w.up + " / 下跌 " + w.down + " / 平盘 " + w.flat +
                 "（涨停 " + (w.strong_up == null ? "—" : w.strong_up) + " · 跌停 " +
                 (w.strong_dn == null ? "—" : w.strong_dn) + "，样本 " + w.n + " 只，涨停口径≥9.8% 近似）");
    }
    el.textContent = parts.length ? ("市场背景｜" + parts.join(" · ")) : "市场背景：数据暂不可用（不编造）";
  }

  /* 预期修正雷达：全部读数来自自建快照库。
     页面只展示「分析师预期怎么变了」这一事实，不宣称它对股价有预测力。 */
  function revisionView(){
    var R = D.revision || {};
    var guide = document.getElementById("revGuide"), kpis = document.getElementById("revKpis");
    var indC  = document.getElementById("revIndChart"), upL = document.getElementById("revUpList");
    var dnL   = document.getElementById("revDownList"), neu = document.getElementById("revNeutral");
    if (!R.ok) {
      var why = R.reason || "快照序列不足";
      guide.innerHTML = "<b>⚠️ 本期不可用</b>：" + esc(why);
      kpis.innerHTML = "";
      var box = '<div class="rv-empty">⚠️ 数据不可用<br><span class="muted">'+esc(why)+'</span><br>'+
                '<span class="muted">本面板依赖自建快照库。样本不足时宁可不给结论，也不猜一个数字。</span></div>';
      indC.innerHTML = upL.innerHTML = dnL.innerHTML = neu.innerHTML = box;
      return;
    }
    var d = R.dist, nb = R.neutral || {};

    guide.innerHTML =
      '窗口 <b>'+esc(R.base_date)+' → '+esc(R.latest)+'</b>（共 '+d.n+' 只可比标的）· 口径 <b>'+esc(R.report_period)+'</b><br>'+
      '「今年一致预期 EPS」只与<b>同一报告期</b>的历史观测比较；报告期一变（如 3/31 → 6/30）就切断，'+
      '否则会把口径切换误读成分析师上修。<b>修正幅度 &gt; '+d.move_thr_pct+'%</b> 记为「上修」，'+
      '&lt; −'+d.move_thr_pct+'% 记为「下修」，中间记为「未动」。<br>'+
      ((R.settle_gap && R.n_settle_moved)
        ? '<span class="muted">⚠️ 报告期切换首日（'+esc(R.settle_gap)+'）另有 <b>'+R.n_settle_moved+' 只</b>的预期被一次性重估'+
          '——那天的一致预期尚未按新报告期收敛，属「口径收敛」而非分析师修正，<b>已从基线中剔除</b>（例如中国中车当日 −37.5%，实为口径切换伪影）。</span><br>'
        : '')+
      '<span class="muted">这是<b>描述性统计</b>：它回答「预期在往哪改」，不回答「改了就一定涨」。'+
      '机构一致预期的历史值免费接口拿不到，本序列完全靠每日快照自建，样本长度 = 快照天数。</span>';

    var pct = function(v){ return (v==null?"—":v.toFixed(2)+"%"); };
    kpis.innerHTML =
      kpiCard("上修", d.up+" 只", d.up_pct+"% · 预期被上调", "var(--red)") +
      kpiCard("未动", d.flat+" 只", d.flat_pct+"% · 幅度在 ±"+d.move_thr_pct+"% 内", "var(--sub)") +
      kpiCard("下修", d.down+" 只", d.down_pct+"% · 预期被下调", "var(--green)") +
      kpiCard("幅度中位数", pct(d.median_pct), "全样本（含未动）", "var(--cyan)") +
      kpiCard("可比标的", d.n+" 只", "同报告期内有两个观测", "var(--blue)");
    function kpiCard(label, value, hint, ac){
      return '<div class="kpi" style="--ac:'+ac+'"><div class="kpi-head"><span class="label">'+label+
             '</span></div><div class="value">'+value+'</div><div class="hint">'+hint+'</div></div>';
    }

    /* ── 行业修正中位数：以 0 为中心的双向条 ── */
    var inds = R.industries || [];
    if (!inds.length) {
      indC.innerHTML = '<div class="rv-empty">行业样本均 &lt;3 只，不给行业结论</div>';
    } else {
      var mx = Math.max.apply(null, inds.map(function(x){return Math.abs(x.median_pct);})) || 1;
      indC.innerHTML = inds.map(function(x){
        var v = x.median_pct, half = Math.abs(v)/mx*48;
        var bar = v>=0
          ? '<div class="rv-bar rv-up" style="left:50%;width:'+half+'%"></div>'
          : '<div class="rv-bar rv-down" style="left:'+(50-half)+'%;width:'+half+'%"></div>';
        return '<div class="rv-row" style="grid-template-columns:104px 1fr 86px">'+
                 '<span class="rv-name" title="'+esc(x.industry)+'">'+esc(x.industry)+'</span>'+
                 '<div class="rv-bar-wrap"><div class="rv-mid"></div>'+bar+'</div>'+
                 '<span class="rv-num" style="color:'+(v>0?"var(--red)":(v<0?"var(--green)":"var(--sub)"))+'">'+
                   (v>0?"+":"")+v.toFixed(2)+'% · n='+x.n+'</span></div>';
      }).join("") + '<div class="rv-legend">正=行业内被整体上修，负=整体下修 · 只展示样本 ≥3 只的行业（更少的样本不给中位数）</div>';
    }

    /* ── 个股上修 / 下修榜 ── */
    function stockRows(list, isUp){
      if (!list || !list.length) return '<div class="rv-empty">无</div>';
      var mx2 = Math.max.apply(null, list.map(function(x){return Math.abs(x.chg_pct);})) || 1;
      return list.map(function(x){
        var half = Math.abs(x.chg_pct)/mx2*48;
        var bar = isUp
          ? '<div class="rv-bar rv-up" style="left:50%;width:'+half+'%"></div>'
          : '<div class="rv-bar rv-down" style="left:'+(50-half)+'%;width:'+half+'%"></div>';
        var pegTxt = x.peg==null ? "PEG —" : "PEG "+x.peg.toFixed(2);
        return '<div class="rv-row" style="grid-template-columns:1fr 96px 88px">'+
                 '<span class="rv-name" title="'+esc(x.name)+' · '+esc(x.industry)+'">'+esc(x.name)+
                   ' <span style="color:var(--sub);font-size:10.5px">'+esc(x.code)+'</span></span>'+
                 '<div class="rv-bar-wrap"><div class="rv-mid"></div>'+bar+'</div>'+
                 '<span class="rv-num" style="color:'+(isUp?"var(--red)":"var(--green)")+'">'+
                   (x.chg_pct>0?"+":"")+x.chg_pct.toFixed(2)+'%</span>'+
                 '<span style="grid-column:1/-1;color:var(--sub);font-size:10.5px;margin-top:-2px">'+
                   'EPS '+x.eps_base+' → '+x.eps_now+' · '+esc(x.industry)+' · '+pegTxt+'</span>'+
               '</div>';
      }).join("");
    }
    upL.innerHTML = stockRows(R.up_top, true);
    dnL.innerHTML = stockRows(R.down_top, false);

    /* ── 行业中性化对照 ── */
    var matched = nb.dist_matched;
    if (!matched || !nb.n) {
      neu.innerHTML = '<div class="rv-empty">行业样本不足（每个行业需 ≥'+(nb.min_industry_n||3)+
                      ' 只），无法做行业中性化对照</div>';
    } else {
      var cmp = function(title, box, cls){
        return '<div class="rv-cmp-box"><div class="t">'+title+'</div>'+
               '<div class="v" style="color:'+cls+'">'+box+'</div></div>';
      };
      var camo = nb.camouflage_list || [], reve = nb.revealed_list || [];
      var fmt1 = function(z){ return (z>0?"+":"")+z.toFixed(2)+"%"; };
      var lines = function(lst, kind){
        return lst.map(function(x){
          var a = fmt1(x.raw_pct), b = fmt1(x.neutral_pct);
          return '· '+esc(x.name)+' <span style="color:var(--sub)">（'+esc(x.industry)+'）</span>：原始 '+a+' → 中性化 '+b;
        }).join("<br>");
      };
      neu.innerHTML =
        '<div class="muted">把每只股票的修正幅度减去<b>所属行业的中位数</b>，剩下的才是「个股自身被修正」的部分。'+
        '样本只有 1~2 只的行业算不出行业中位数，一律留空（不倒推、不填 0）。</div>'+
        '<div class="rv-cmp">'+
          cmp("原始上修比例", nb.dist_matched.up_pct+'%', "var(--red)") +
          '<div style="color:var(--sub);font-size:20px">→</div>' +
          cmp("行业中性化后", nb.up_pct+'%', "var(--red)") +
        '</div>'+
        '<div class="rv-legend">可比子样本 <b>'+nb.n+'</b> 只'+
          (nb.n_insufficient ? '（另有 '+nb.n_insufficient+' 只因行业样本 &lt;'+nb.min_industry_n+' 只未做中性化）' : '')+
          '<br>原始：上修 '+matched.up+' / 未动 '+matched.flat+' / 下修 '+matched.down+
          ' &nbsp;·&nbsp; 中性化后：上修 '+nb.up+' / 未动 '+nb.flat+' / 下修 '+nb.down+'</div>'+
        (camo.length
          ? '<div class="rv-warn"><b>⚠️ '+nb.camouflage_n+' 只「行业共同修正」伪装：</b>'+
            '原始看是上修/下修，扣掉行业共同变动后变得不显著——这类预期变化来自<b>整个行业</b>，'+
            '不是分析师对这家公司的独立判断。<br>'+lines(camo)+'</div>'
          : '<div class="rv-legend" style="color:var(--cyan)">本窗口没有「原始显著、中性化后消失」的行业伪装。</div>')+
        (reve.length
          ? '<div class="rv-warn" style="border-color:rgba(63,211,194,.35);background:rgba(63,211,194,.06)">'+
            '<b>🔍 '+nb.revealed_n+' 只「个股修正被行业掩盖」：</b>'+
            '原始看是「未动」，扣掉行业整体变动后反而是<b>独立上修/下修</b>——'+
            '它的行业在往反方向走，把个股自身的修正抵消掉了，只看原始幅度会漏掉。<br>'+lines(reve)+'</div>'
          : '')+
        '<div class="rv-legend">'+esc(R.note||"")+'</div>';
    }
  }

  function newsView(){
    var news = D.news || [], notices = D.notices || [];
    var guide = document.getElementById("newsGuide");
    var el = document.getElementById("newsList");
    if (!news.length && !notices.length) { guide.innerHTML="<b>⚠️ 资讯暂不可用</b>（接口失败，诚实空态，绝不填充）；估值数据不受影响。"; el.innerHTML=""; return; }
    var total = notices.length + news.reduce(function(s,x){return s+x.items.length;},0);
    guide.innerHTML = "低估池 Top10 个股 · 公告 <b>"+notices.length+"</b> 条 + 新闻 <b>"+(total-notices.length)+"</b> 条。事件驱动为估值研究的辅助参考，不构成操作建议。";
    var h = "";
    if (notices.length) {
      h += '<div class="news-sec"><h3>📄 公告（'+notices.length+'）</h3>';
      notices.forEach(function(n){
        h += '<div class="news-item"><span class="s">公告</span><a class="t" href="'+n.url+'" target="_blank" rel="noopener">'+esc(n.title)+'</a><span class="d">'+esc(n.date)+'</span></div>';
      });
      h += '</div>';
    }
    if (news.length) {
      news.forEach(function(x){
        h += '<div class="news-sec"><h3>📰 '+esc(x.name)+'（'+x.items.length+'）</h3>';
        x.items.forEach(function(it){
          h += '<div class="news-item"><span class="s">新闻</span><a class="t" href="'+it.url+'" target="_blank" rel="noopener">'+esc(it.title)+'</a><span class="d">'+esc(it.date)+'</span></div>';
        });
        h += '</div>';
      });
    }
    el.innerHTML = h;
  }

  renderMarketLine();
  renderScoreBits();
  scatterChart();
  donutChart();
  indChart();
  indPegChart();
  bubbleChart();
  riskTable();
  quadChart();
  spreadChart();
  corridorChart();
  coverageChart();
  render();
  newsView(); revisionView();   // 预渲染各 Tab 视图（切换秒开）
})();
</script>
</body>
</html>
"""
    # 静态文案里若出现报告期，必须用真实值替换而不是写死「最新报告期」：
    # 数据缺失时退回中性措辞，绝不猜一个日期填进去。
    rp_short = str((data.get("meta") or {}).get("report_period_short") or "").strip()
    out = HTML.replace("__PAYLOAD__", payload)
    return out.replace("__RP_SHORT__", rp_short if rp_short else "最新报告期")


def write_html(html: str, out_path: str) -> None:
    """写 HTML 文件（自动建目录，原子替换）。"""
    out_p = Path(out_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_p.with_suffix(out_p.suffix + ".tmp")
    tmp.write_text(html, encoding="utf-8")
    os.replace(tmp, out_p)


def write_latest_json(data: dict, out_html_path: str) -> str:
    """将结构化快照原子写入同目录 peg_latest.json（供面板 /api/p/valuation/data 直读）。"""
    out_p = Path(out_html_path).resolve().parent / "peg_latest.json"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, out_p)
    return str(out_p)


def print_health(t0: float) -> None:
    """打印数据源健康报告（给粉丝看：每个源是否可用、取了多少条、耗时）。"""
    print("-" * 60)
    print("数据源健康报告（运行透明化）:")
    for name, h in HEALTH.items():
        print(f"  {name:<12} {h['status']:<8} 数据 {h['items']:>5} 条 | 调用成功 {h['ok']} 次 / 失败 {h['fail']} 次 | 耗时 {h['time']:.1f}s")
    print(f"总耗时 {time.time()-t0:.0f}s")

def main():
    ap = argparse.ArgumentParser(description="PEG 估值选股仪表盘生成器（自包含单文件）")
    ap.add_argument("--candidates", type=int, default=120,
                    help="候选池大小（默认 120；支持 200/500/1000，越大越接近全市场，耗时越久，约 0.6s/只）")
    ap.add_argument("--out", default="output/peg_dashboard.html", help="输出 HTML 路径")
    ap.add_argument("--skip-fin", action="store_true", help="跳过财务拉取（调试用）")
    ap.add_argument("--keep-financials", action="store_true",
                    help="保留金融/地产行业（默认剔除：杠杆经营，PEG 适用性有限）")
    ap.add_argument("--quantile", type=float, default=0.20,
                    help="低估名单分位比例（默认 0.20 = PEG 最低 20%%）")
    ap.add_argument("--rebuild-snapshots", action="store_true",
                    help="仅从 cache/ 历史 JSON 回填 point-in-time 快照库后退出")
    ap.add_argument("--rebuild-exits", action="store_true",
                    help="仅用快照表重建出池记录 cache/exits.csv 后退出")
    ap.add_argument("--with-fin", action="store_true",
                    help="配合 --rebuild-exits：按报告期联网补财务快照，让出池原因精确到具体指标")
    ap.add_argument("--backfill-exit-prices", action="store_true",
                    help="拉腾讯前复权日线补出池后价格，并汇总幸存者偏差幅度")
    ap.add_argument("--exit-limit", type=int, default=0,
                    help="配合 --backfill-exit-prices：最多补多少只（0 = 全部）")
    ap.add_argument("--score", default=None,
                    help="六维打分快照路径（默认 projects/panel-v2/data/panel_v2/score/latest.json；测试可指向假文件）")
    ap.add_argument("--cache-dir", default=None,
                    help="缓存与 point-in-time 快照目录（便携版用于持久化到 app/ 之外）")
    args = ap.parse_args()
    if args.cache_dir:
        set_cache_dir(args.cache_dir)

    if args.rebuild_snapshots:
        p = rebuild_snapshots_from_cache()
        print(f"✓ 快照库已从历史缓存回填: {p}" if p else "!!! 无可用历史缓存")
        e = rebuild_exits_from_snapshots(fetch_fin=args.with_fin)
        if e:
            with open(e, encoding="utf-8", newline="") as f:
                n = sum(1 for _ in csv.DictReader(f))
            print(f"✓ 已重建出池记录 {n} 条: {e}")
        return

    if args.rebuild_exits:
        e = rebuild_exits_from_snapshots(fetch_fin=args.with_fin)
        if e:
            with open(e, encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            by_reason: dict[str, int] = {}
            for r in rows:
                by_reason[r.get("reason") or "未分类"] = by_reason.get(r.get("reason") or "未分类", 0) + 1
            print(f"✓ 出池记录 {len(rows)} 条: {e}")
            for k, v in sorted(by_reason.items(), key=lambda x: -x[1]):
                print(f"    {k:<12} {v} 只")
        else:
            print("!!! 快照表不足两期，无法重建出池记录")
        return

    if args.backfill_exit_prices:
        r = backfill_exit_prices(limit=args.exit_limit)
        print(f"✓ 已补出池后价格: {r['filled']}/{r['total']} 只")
        print(json.dumps(exit_bias_summary(), ensure_ascii=False, indent=2))
        return

    t0 = time.time()
    print("=" * 60)
    print("PEG 估值选股仪表盘 · 数据管道启动")
    print("=" * 60)

    ws_dir = (
        Path(os.environ["PANEL_V2_WS"]).expanduser().resolve()
        if os.environ.get("PANEL_V2_WS")
        else Path(__file__).resolve().parents[3]
    )

    use_eltdx = (
        not args.skip_fin
        and _eltdx_src is not None
        and _eltdx_src.is_eltdx_available()
    )
    eltdx_endpoints = None
    mode_fin = "eltdx" if use_eltdx else "em"
    fin_rows: list[dict] = []
    universe: list[dict] = []
    finance_map: dict[str, dict] = {}
    cands: list[dict] = []
    report_period, report_label = "", ""
    quotes: dict[str, dict] = {}
    market: dict = {"idx": [], "width": None}
    pool: list[dict] = []
    notices: list[dict] = []
    reports: list[dict] = []
    news: list[dict] = []

    if use_eltdx:
        print("[1/4] ELTDX 全市场财务粗筛 + F10 摘要同比复核…")
        try:
            eltdx_endpoints = _eltdx_src.probe_f10_endpoints()
            cands, report_period, report_label, finance_map, f_stats = (
                _eltdx_src.fetch_eltdx_financial_screen(
                    ws_dir=ws_dir,
                    max_n=args.candidates,
                    exclude_financial=not args.keep_financials,
                    quota_ratio=INDUSTRY_QUOTA_RATIO,
                    quota_min=INDUSTRY_QUOTA_MIN,
                    strategy_params=STRATEGY_PARAMS,
                    is_excluded_fn=is_excluded,
                    is_fin_ind_fn=is_financial_industry,
                    endpoints=eltdx_endpoints,
                )
            )
            _health("ELTDX财务与F10摘要", bool(cands), len(cands), elapsed=float(f_stats.get("elapsed") or 0))
            if cands:
                print(
                    f"      报告期 {report_label} | 扫描 {f_stats.get('n_all')} 只 → 复核 {f_stats.get('n_verified')} 只 → 候选池 {len(cands)} 只 ({f_stats.get('elapsed')}s)"
                )
            else:
                print("  [WARN] ELTDX 财务粗筛返回空，降级到原有东财/新浪通道…")
                use_eltdx = False
                mode_fin = "em"
        except Exception as exc:
            print(f"  [WARN] ELTDX 财务粗筛异常（{type(exc).__name__}: {exc}），降级到原有通道…")
            _health("ELTDX财务与F10摘要", False, 0)
            use_eltdx = False
            mode_fin = "em"

    if not use_eltdx:
        # 1. 全市场财务快照（降级：东财 datacenter → 新浪全市场排行）
        report_period, report_label = detect_latest_report_period()
        print(f"[1/5] 拉取全市场财务快照（报告期 {report_label}）…")
        mode_fin = "em"
        fin_rows = [] if args.skip_fin else fetch_em_financial(report_period)
        if not fin_rows:
            print("  !!! 东财业绩报表不可用，降级到新浪全市场排行（无 EPS/净利同比/ROE 字段）…")
            t_sina = time.time()
            universe = fetch_sina_universe()
            _health("新浪全市场排行", bool(universe), len(universe), elapsed=time.time() - t_sina)
            mode_fin = "sina"
            if not universe:
                print("  !!! 备用源也不可用，尝试缓存兜底…")
                cached = load_latest_cache()
                if cached and cached.get("pool"):
                    cached["meta"] = dict(cached.get("meta") or {})
                    cached["meta"]["cache_mode"] = True
                    cached["meta"]["cache_date"] = (cached.get("generated") or {}).get("date", "未知")
                    attach_scores(cached, args.score)
                    write_html(render_html(cached), args.out)
                    write_latest_json(cached, args.out)
                    print(f"  ✓ 已用缓存数据生成（缓存日期 {cached['meta']['cache_date']}）")
                    print_health(t0)
                    return
                print("!!! 所有数据源与缓存均不可用，终止（不生成含模拟数据的文件）")
                sys.exit(1)
        print(f"      财务数据 {len(fin_rows) if mode_fin=='em' else len(universe)} 条（来源：{'东财业绩报表' if mode_fin=='em' else '新浪全市场（降级）'}）")

        if mode_fin == "em":
            keep_txt = "（含金融地产）" if args.keep_financials else "（已剔除金融/地产，单行业配额 8%）"
            print(f"[2/5] 粗筛候选池（盈利+净利正增长+ROE>3%{keep_txt}，取前 {args.candidates}）…")
            cands = build_candidates(fin_rows, args.candidates,
                                     exclude_financial=not args.keep_financials)
        else:
            print(f"[2/5] 降级粗筛（PE>0 + 市值50~3000亿，取前 {args.candidates}）…")
            cands = build_candidates_fallback(universe, args.candidates)

    if not cands:
        print("!!! 候选池为空，终止")
        sys.exit(1)
    ind_top: dict[str, int] = {}
    for c in cands:
        ind_top[c["industry"]] = ind_top.get(c["industry"], 0) + 1
    top3 = sorted(ind_top.items(), key=lambda x: -x[1])[:3]
    print("      池内行业 Top3: " + " / ".join(f"{k} {v}只" for k, v in top3))
    codes = [c["code"] for c in cands]

    if use_eltdx:
        # 2. ELTDX 实时行情 + 四大指数 + 880005/880006 宽度
        print("[2/4] ELTDX 实时行情与市场宽度（880005/880006）…")
        t_q = time.time()
        quotes, market = _eltdx_src.fetch_eltdx_quotes_and_market(codes, finance_map)
        _health("ELTDX实时行情", len(quotes) > 0, len(quotes), elapsed=time.time() - t_q)
        w = market.get("width") or {}
        _health("ELTDX市场宽度", bool(w.get("n")), int(w.get("n") or 0))
        print(f"      行情 {len(quotes)}/{len(codes)} 只 | 指数 {len(market.get('idx') or [])} 个 | 涨{w.get('up', '—')}/跌{w.get('down', '—')}")

        # 停牌过滤（非交易日跳过）
        tradable = {c: (quotes.get(c, {}).get("turnover_pct") or 0) > 0 for c in codes}
        market_open = sum(tradable.values()) > max(1, len(codes) * 0.5)
        EXCLUDED_COUNTS["st_delisted"] = 0
        if market_open:
            drop_susp = [c for c in cands if not tradable.get(c["code"], True)]
            if drop_susp:
                cands = [c for c in cands if c not in drop_susp]
                codes = [c["code"] for c in cands]
            EXCLUDED_COUNTS["suspended"] = len(drop_susp)
        else:
            EXCLUDED_COUNTS["suspended"] = 0

        # 3. ELTDX F10 一致预期 + 估值历史分位 + 财报同比
        print(f"[3/4] ELTDX F10 一致预期与估值分位（{len(cands)} 只，6 并发）…")
        t_c = time.time()
        eltdx_map = _eltdx_src.fetch_eltdx_consensus_and_valuation(
            codes, endpoints=eltdx_endpoints, report_period=report_period
        )
        pool = compute_peg_from_eltdx(cands, quotes, eltdx_map)
        n_pf = sum(1 for p in pool if p.get("eps_cur") is not None)
        n_pe = sum(1 for p in pool if p.get("pe3y_pct") is not None)
        _health("ELTDX一致预期", n_pf > 0, n_pf, elapsed=time.time() - t_c)
        _health("ELTDX估值分位", n_pe > 0, n_pe)
        print(f"      一致预期 {n_pf}/{len(pool)} 只 | PE历史分位 {n_pe}/{len(pool)} 只 ({time.time() - t_c:.1f}s)")
    else:
        # 原有降级通道：腾讯行情 + 同花顺一致预期 + Baostock PE 分位
        print("[3/5] 实时行情校准（PE/PB/市值）…")
        t_ten = time.time()
        quotes = tencent_quote(codes)
        _health("腾讯行情", len(quotes) > 0, len(quotes), elapsed=time.time() - t_ten)
        if len(quotes) < max(1, int(len(codes) * 0.5)):
            t_sinaq = time.time()
            q2 = sina_hq_quote(codes)
            _health("新浪行情(降级)", len(q2) > 0, len(q2), elapsed=time.time() - t_sinaq)
            for k, v in q2.items():
                quotes.setdefault(k, v)
        drop_st = [c for c in cands
                   if is_excluded(quotes.get(c["code"], {}).get("name") or c["name"], c["code"])]
        if drop_st:
            cands = [c for c in cands if c not in drop_st]
            codes = [c["code"] for c in cands]
        EXCLUDED_COUNTS["st_delisted"] = len(drop_st)
        tradable = {c: (quotes.get(c, {}).get("turnover_pct") or 0) > 0 for c in codes}
        market_open = sum(tradable.values()) > max(1, len(codes) * 0.5)
        if market_open:
            drop_susp = [c for c in cands if not tradable.get(c["code"], True)]
            if drop_susp:
                cands = [c for c in cands if c not in drop_susp]
                codes = [c["code"] for c in cands]
            EXCLUDED_COUNTS["suspended"] = len(drop_susp)
        else:
            EXCLUDED_COUNTS["suspended"] = 0
        print(f"[4/5] 逐只拉取同花顺一致预期并计算 PEG（{len(cands)} 只）…")
        pool = compute_peg(cands, quotes)
        try:
            cur_pe = {p["code"]: p["pe_ttm"] for p in pool if p.get("pe_ttm")}
            pe3y = fetch_pe_pct([p["code"] for p in pool if p["code"] in cur_pe], cur_pe)
            for p in pool:
                p["pe3y_pct"] = pe3y.get(p["code"])
        except Exception:
            for p in pool:
                p["pe3y_pct"] = None

    # 多口径 PEG + 口径一致性 + 分位名单 + 行业中性化
    peg_meta = add_peg_metrics(pool)
    quant_meta = add_quantile_band(pool, args.quantile)
    neutral_meta = add_industry_neutral(pool)
    print(f"    多口径：三口径均有值 {peg_meta['n_triple']} 只 | "
          f"秩相关(PEG_1y vs PEG_cagr) {peg_meta['spearman_1y_cagr']} | "
          f"口径一致 {peg_meta['consistent_n']} 只")

    generated = data_asof_dt()
    _rp_short, _rp_basis = _report_short_label(report_period)
    sources_list = (
        ["ELTDX 财务与F10摘要", "ELTDX 实时行情与880005/880006宽度", "ELTDX F10机构一致预期",
         "ELTDX F10估值历史分位", "ths_board.db 二级行业", "ELTDX F10公告/研报/新闻"]
        if use_eltdx else
        ["东财数据中心业绩报表", "腾讯财经实时行情", "同花顺机构一致预期", "东财个股新闻/公告"]
    )
    data = {
        "generated": {"date": generated.strftime("%Y-%m-%d"), "time": generated.strftime("%H:%M:%S"),
                       "weekday": "周" + "一二三四五六日"[generated.weekday()]},
        "meta": {
            "report_period": report_label,
            "report_period_short": _rp_short,
            "report_basis": _rp_basis,
            "sources": sources_list,
            "candidate_limit": args.candidates,
            "exclude_financial": not args.keep_financials,
            "excluded": dict(EXCLUDED_COUNTS),
            "industry_quota": max(INDUSTRY_QUOTA_MIN, int(args.candidates * INDUSTRY_QUOTA_RATIO)),
            "peg_metrics": peg_meta,
            "quantile": quant_meta,
            "neutral": neutral_meta,
            "cache_mode": False,
            "degraded": mode_fin == "sina",
            "health": {k: v["status"] for k, v in HEALTH.items()},
        },
        "pool": pool,
    }
    try:
        attach_scores(data, args.score)
        _si = (data.get("meta") or {}).get("score") or {}
        print(f"      六维打分 asof={_si.get('asof')} · 匹配 {_si.get('n_matched')}/{_si.get('n_pool')} 只"
              + (f" · {_si.get('reason')}" if _si.get("reason") else ""))
    except Exception as e:
        print(f"  [WARN] 六维打分关联失败（显示「—」）: {e}")
        data.setdefault("meta", {})["score"] = {"ok": False, "reason": f"关联异常：{type(e).__name__}"}

    ok_pool = sorted([p for p in pool if p.get("peg") is not None], key=lambda x: x["peg"])
    if use_eltdx:
        print("[4/4] ELTDX F10 事件资讯（低估池 Top15 公告 / 机构研报 / 新闻）…")
        t_ev = time.time()
        try:
            notices, reports, news = _eltdx_src.fetch_eltdx_events_top(
                ok_pool, ws_dir, n=15, per=3, endpoints=eltdx_endpoints
            )
            _health("ELTDX公告", bool(notices), len(notices), elapsed=time.time() - t_ev)
            _health("ELTDX研报", bool(reports), len(reports))
            _health("ELTDX新闻", bool(news), sum(len(x["items"]) for x in news))
            print(f"      公告 {len(notices)} 条 | 研报 {len(reports)} 篇 | 新闻 {sum(len(x['items']) for x in news)} 条 ({time.time() - t_ev:.1f}s)")
        except Exception as exc:
            print(f"  [WARN] ELTDX 事件资讯获取失败: {exc}")
    else:
        print("[5/5] 市场环境 / 资讯（低估池 Top10）…")
        try:
            market["idx"] = fetch_idx_quotes()
            all_codes = [str(r.get("SECURITY_CODE") or r.get("code") or "")
                         for r in (fin_rows if mode_fin == "em" else universe)]
            all_codes = [c for c in all_codes if c]
            market["width"] = fetch_market_width(all_codes)
            _health("市场宽度统计", bool(market["width"] and market["width"]["n"]), market["width"]["n"])
        except Exception as e:
            print(f"  [WARN] 市场环境获取失败（空态显示）: {e}")
            _health("市场宽度统计", False, 0)
        try:
            news = fetch_news_top(ok_pool, 10, 3)
            _health("个股新闻", bool(news), sum(len(x["items"]) for x in news))
        except Exception:
            _health("个股新闻", False, 0)
        try:
            notices = fetch_notices_top(ok_pool, 10, 3)
            _health("个股公告", bool(notices), len(notices))
        except Exception:
            _health("个股公告", False, 0)

    data["meta"]["health"] = {k: v["status"] for k, v in HEALTH.items()}
    data["market"] = market
    data["news"] = news
    data["notices"] = notices
    data["reports"] = reports
    data["klines"] = {}

    # 5. point-in-time 快照落库 -> 计算预期修正雷达
    try:
        snap = append_snapshot(data, fin_rows=fin_rows)
        if snap:
            print(f"  ✓ 已追加 point-in-time 快照: {snap}")
    except Exception as e:
        print(f"  [WARN] 快照写入失败: {e}")

    try:
        rev = build_revision_radar()
        data["revision"] = rev
        if rev.get("ok"):
            d0 = rev["dist"]
            print(f"      修正雷达 {rev['base_date']}→{rev['latest']}（{rev['report_period']}）: "
                  f"上修 {d0['up']} / 未动 {d0['flat']} / 下修 {d0['down']}（n={d0['n']}）")
        else:
            print(f"  [WARN] 修正雷达不可用（空态显示）: {rev.get('reason')}")
    except Exception as e:
        print(f"  [WARN] 修正雷达计算失败（空态显示）: {e}")
        data["revision"] = {"ok": False, "reason": f"计算异常: {e}"}

    # 6. 渲染 HTML + 原子写 peg_latest.json + 缓存
    write_html(render_html(data), args.out)
    try:
        latest_json = write_latest_json(data, args.out)
        print(f"  ✓ 已输出结构化快照: {latest_json}")
    except Exception as e:
        print(f"  [WARN] peg_latest.json 写入失败: {e}")
    try:
        cache_path = save_cache(data)
        print(f"  ✓ 已缓存当日数据: {cache_path}")
    except Exception as e:
        print(f"  [WARN] 缓存写入失败: {e}")

    elapsed = time.time() - t0
    valid_n = sum(1 for p in pool if p["data_ok"])
    ok_n = sum(1 for p in pool if p["peg"] is not None and p["peg"] < 1)
    print("=" * 60)
    print(f"完成！耗时 {elapsed:.0f}s | 输出: {args.out}")
    print(f"文件大小: {os.path.getsize(args.out)/1024:.0f} KB（自包含，无外部依赖）")
    print(f"候选池 {len(pool)} 只 | 有效 PEG {valid_n} 只 | "
          f"本期低估名单(最低{int(args.quantile*100)}%分位) {quant_meta['n_selected']} 只 | "
          f"PEG<1 共 {ok_n} 只（展示标签，不作为选池依据）")
    print("双击 HTML 即可打开。要更新数据，重新运行本脚本。")
    print_health(t0)
    print("=" * 60)


if __name__ == "__main__":
    main()
