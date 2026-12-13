# -*- coding: utf-8 -*-
"""独立扩展行情门面（eltdx.MacExClient，端口 7727，与 A 股 7709 完全隔离）。

用于美股 / 港股 / 美日韩国际指数 / 港股指数的检索、K 线、分时与报价查询：
- 独立线程锁 `_EX_LOCK` 与目录热身单飞锁，绝不触碰 `app/core/quotes.py` 的 A 股 `_CLIENT` / `_LOCK`；
- 独立连接 `MAC_EX_HOSTS`（7727 端口），与 A 股 7709 物理隔离、零通道竞争；
- 短连接 `with MacExClient(timeout=timeout)` + 分业务短 TTL 内存缓存 + 双层全域搜索引擎 + 全量异常兜底，
  永不向外抛异常。
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
import threading
import time
import unicodedata
from datetime import date as dt_date
from datetime import datetime as dt_datetime
from datetime import time as dt_time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import unquote

from . import paths as _paths_mod
from .paths import WS

logger = logging.getLogger(__name__)

ELTDX_DIR = WS / "envs" / "qmt312"
DEFAULT_INTL_MARKET = 12  # ExMarket.INTL_INDEX
HK_INDEX_MARKET = 27  # ExMarket.HK_INDEX
HK_MAIN_MARKET = 31  # ExMarket.HK_MAIN_BOARD
HK_GEM_MARKET = 48  # ExMarket.HK_GEM
US_STOCK_MARKET = 74  # ExMarket.US_STOCK
HK_STOCK_MARKETS: Tuple[int, int] = (HK_MAIN_MARKET, HK_GEM_MARKET)
CATALOG_MARKETS: Tuple[int, ...] = (
    US_STOCK_MARKET,
    HK_MAIN_MARKET,
    HK_GEM_MARKET,
    DEFAULT_INTL_MARKET,
    HK_INDEX_MARKET,
)
DEFAULT_INTL_CODES: tuple[str, ...] = ("A_DJI", "A_SPX", "A_IXIC", "NK0Y", "C_NQJP", "D_NQKR")
DEFAULT_EX_TIMEOUT_S = 4.0
DEFAULT_EX_KLINE_TIMEOUT_S = 5.0
DEFAULT_EX_CATALOG_TIMEOUT_S = 10.0

EX_KLINE_TTL_S = 30.0
EX_INTRADAY_TTL_S = 15.0
EX_QUOTE_TTL_S = 15.0
EX_CATALOG_TTL_S = 24 * 3600.0
_EX_KLINE_PAGE_MAX = 700
_EX_CACHE_MAX_ITEMS = 256
_CATALOG_FETCH_PAGE = 20000

_EX_LOCK = threading.Lock()
_EX_CACHE_LOCK = threading.Lock()
_CATALOG_LOCK = threading.Lock()
_CATALOG_WARM_LOCK = threading.Lock()

_DEFAULT_OUT_DIR: Path = _paths_mod.OUT_DIR
_CATALOG_CACHE_PATH: Optional[Path] = None

# (cache_ns, market, primary_ex_code, fallbacks, ...) -> (monotonic_ts, payload)
_KLINE_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
_INTRADAY_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
_QUOTE_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
# (cache_ns, market, ex_code) -> "YYYYMMDD"（由日线查询顺带记录，辅助分时/报价补全日期）
_LATEST_DAY_MEMO: Dict[Tuple[Any, int, str], str] = {}

_US_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,9}$")
_HK_DIGITS_RE = re.compile(r"^\d{4,5}$")


def _spec(
    code: str,
    market: int,
    ex_code: str,
    name: str,
    *,
    fallbacks: Tuple[str, ...] = (),
    decimals: int = 2,
    kind: str = "外盘",
    is_stock: bool = False,
) -> Dict[str, Any]:
    return {
        "code": code,
        "market": int(market),
        "ex_code": ex_code,
        "fallbacks": tuple(fallbacks),
        "name": name,
        "decimals": int(decimals),
        "kind": kind,
        "is_stock": bool(is_stock),
    }


GLOBAL_INDEX_SPECS: Dict[str, Dict[str, Any]] = {
    # 美日韩 Hero 规范代码（与前端/Yahoo 符号一致）
    "^IXIC": _spec("^IXIC", DEFAULT_INTL_MARKET, "A_IXIC", "纳斯达克"),
    "^GSPC": _spec("^GSPC", DEFAULT_INTL_MARKET, "A_SPX", "标普500"),
    "^DJI": _spec("^DJI", DEFAULT_INTL_MARKET, "A_DJI", "道琼斯"),
    "^N225": _spec("^N225", DEFAULT_INTL_MARKET, "NK0Y", "日经225", fallbacks=("C_NQJP",)),
    "^KS11": _spec("^KS11", DEFAULT_INTL_MARKET, "D_NQKR", "韩国KOSPI"),
    "NQ=F": _spec("NQ=F", DEFAULT_INTL_MARKET, "A_NDX", "纳指期货"),
    "^HSI": _spec("^HSI", HK_INDEX_MARKET, "HSI", "恒生指数"),
    # 直接传 eltdx 扩展代码兼容
    "A_IXIC": _spec("A_IXIC", DEFAULT_INTL_MARKET, "A_IXIC", "纳斯达克"),
    "A_SPX": _spec("A_SPX", DEFAULT_INTL_MARKET, "A_SPX", "标普500"),
    "A_DJI": _spec("A_DJI", DEFAULT_INTL_MARKET, "A_DJI", "道琼斯"),
    "A_NDX": _spec("A_NDX", DEFAULT_INTL_MARKET, "A_NDX", "纳斯达克100"),
    "NK0Y": _spec("NK0Y", DEFAULT_INTL_MARKET, "NK0Y", "日经225期指", fallbacks=("C_NQJP",)),
    "C_NQJP": _spec("C_NQJP", DEFAULT_INTL_MARKET, "C_NQJP", "纳斯达克日本"),
    "D_NQKR": _spec("D_NQKR", DEFAULT_INTL_MARKET, "D_NQKR", "纳斯达克韩国"),
    "A_SOX": _spec("A_SOX", DEFAULT_INTL_MARKET, "A_SOX", "费城半导体"),
    "A_HXC": _spec("A_HXC", DEFAULT_INTL_MARKET, "A_HXC", "金龙中国指数"),
    "CNY0": _spec("CNY0", DEFAULT_INTL_MARKET, "CNY0", "富时A50期指"),
    "HSI": _spec("HSI", HK_INDEX_MARKET, "HSI", "恒生指数"),
    "HZ5017": _spec("HZ5017", HK_INDEX_MARKET, "HZ5017", "恒生科技指数"),
    "B_DAX": _spec("B_DAX", DEFAULT_INTL_MARKET, "B_DAX", "德国DAX"),
}

# 将 (market, ex_code) 归一到首选规范指数码，防全量目录与内置指数表产生重复项
_EX_PAIR_TO_CANONICAL: Dict[Tuple[int, str], str] = {
    (DEFAULT_INTL_MARKET, "A_IXIC"): "^IXIC",
    (DEFAULT_INTL_MARKET, "A_SPX"): "^GSPC",
    (DEFAULT_INTL_MARKET, "A_DJI"): "^DJI",
    (DEFAULT_INTL_MARKET, "NK0Y"): "^N225",
    (DEFAULT_INTL_MARKET, "C_NQJP"): "^N225",
    (DEFAULT_INTL_MARKET, "D_NQKR"): "^KS11",
    (DEFAULT_INTL_MARKET, "A_NDX"): "NQ=F",
    (DEFAULT_INTL_MARKET, "A_SOX"): "A_SOX",
    (DEFAULT_INTL_MARKET, "A_HXC"): "A_HXC",
    (DEFAULT_INTL_MARKET, "CNY0"): "CNY0",
    (DEFAULT_INTL_MARKET, "B_DAX"): "B_DAX",
    (HK_INDEX_MARKET, "HSI"): "HSI",
    (HK_INDEX_MARKET, "HZ5017"): "HZ5017",
}

# Tier 0 内置高频种子表（~125 热门美股/美股ETF/港股龙头/核心外盘指数，0ms 瞬时可搜）
# 每项: (canonical_code, name, kind, market, ex_code, aliases_tuple)
_GLOBAL_SEED_RAW: Tuple[Tuple[str, str, str, int, str, Tuple[str, ...]], ...] = (
    # --- 热门美股科技 / 半导体 / AI / 巨头 ---
    ("NVDA.US", "英伟达", "美股", US_STOCK_MARKET, "NVDA", ("nvidia", "ywd", "geforce", "cuda")),
    ("AMD.US", "超威半导体", "美股", US_STOCK_MARKET, "AMD", ("amd", "advanced micro devices", "cwbdt", "cw", "苏妈")),
    ("AAPL.US", "苹果", "美股", US_STOCK_MARKET, "AAPL", ("apple", "pg", "iphone")),
    ("TSLA.US", "特斯拉", "美股", US_STOCK_MARKET, "TSLA", ("tesla", "tsl")),
    ("MSFT.US", "微软", "美股", US_STOCK_MARKET, "MSFT", ("microsoft", "wr")),
    ("GOOGL.US", "谷歌A", "美股", US_STOCK_MARKET, "GOOGL", ("谷歌", "google", "alphabet", "gg", "gga")),
    ("GOOG.US", "谷歌C", "美股", US_STOCK_MARKET, "GOOG", ("谷歌", "google", "alphabet", "gg", "ggc")),
    ("AMZN.US", "亚马逊", "美股", US_STOCK_MARKET, "AMZN", ("amazon", "ymx")),
    ("META.US", "Meta", "美股", US_STOCK_MARKET, "META", ("脸书", "facebook", "fb", "ls")),
    ("TSM.US", "台积电", "美股", US_STOCK_MARKET, "TSM", ("tsmc", "taiwan semiconductor", "tjd")),
    ("AVGO.US", "博通", "美股", US_STOCK_MARKET, "AVGO", ("broadcom", "bt")),
    ("ASML.US", "阿斯麦", "美股", US_STOCK_MARKET, "ASML", ("asml", "asm", "光刻机")),
    ("ARM.US", "Arm", "美股", US_STOCK_MARKET, "ARM", ("arm holdings", "安谋")),
    ("INTC.US", "英特尔", "美股", US_STOCK_MARKET, "INTC", ("intel", "yte")),
    ("MU.US", "美光科技", "美股", US_STOCK_MARKET, "MU", ("美光", "micron", "mg", "mgkj")),
    ("QCOM.US", "高通", "美股", US_STOCK_MARKET, "QCOM", ("qualcomm", "gt")),
    ("SMCI.US", "超微电脑", "美股", US_STOCK_MARKET, "SMCI", ("super micro", "supermicro", "cwdn")),
    ("ORCL.US", "甲骨文", "美股", US_STOCK_MARKET, "ORCL", ("oracle", "jgw")),
    ("CRM.US", "赛富时", "美股", US_STOCK_MARKET, "CRM", ("salesforce", "sfs")),
    ("PLTR.US", "Palantir", "美股", US_STOCK_MARKET, "PLTR", ("帕兰提尔", "pltr")),
    ("NFLX.US", "奈飞", "美股", US_STOCK_MARKET, "NFLX", ("netflix", "nf", "网飞")),
    ("UBER.US", "优步", "美股", US_STOCK_MARKET, "UBER", ("uber", "yb")),
    ("COIN.US", "Coinbase", "美股", US_STOCK_MARKET, "COIN", ("coinbase", "coinbase global")),
    ("MSTR.US", "Strategy", "美股", US_STOCK_MARKET, "MSTR", ("微策", "微策略", "microstrategy", "wc", "wcl")),
    ("LLY.US", "礼来", "美股", US_STOCK_MARKET, "LLY", ("eli lilly", "lilly", "ll")),
    ("NVO.US", "诺和诺德", "美股", US_STOCK_MARKET, "NVO", ("novo nordisk", "nhnd")),
    ("JPM.US", "摩根大通", "美股", US_STOCK_MARKET, "JPM", ("jpmorgan", "jp morgan", "mgdt")),
    ("GS.US", "高盛", "美股", US_STOCK_MARKET, "GS", ("goldman sachs", "goldman", "gs")),
    ("BRK.B.US", "伯克希尔B", "美股", US_STOCK_MARKET, "BRK.B", ("伯克希尔", "伯克希尔哈撒韦", "伯克希尔哈撒韦 b", "berkshire", "brkb", "bkxe", "bkxeb", "巴菲特")),
    ("BRK.A.US", "伯克希尔A", "美股", US_STOCK_MARKET, "BRK.A", ("伯克希尔哈撒韦 a", "berkshire a", "brka", "bkxea")),
    ("WMT.US", "沃尔玛", "美股", US_STOCK_MARKET, "WMT", ("walmart", "wem")),
    ("COST.US", "开市客", "美股", US_STOCK_MARKET, "COST", ("好市多", "costco", "ksk", "hsd")),
    ("DIS.US", "迪士尼", "美股", US_STOCK_MARKET, "DIS", ("disney", "dsn")),
    ("NKE.US", "耐克", "美股", US_STOCK_MARKET, "NKE", ("nike", "nk")),
    ("BA.US", "波音", "美股", US_STOCK_MARKET, "BA", ("boeing", "by")),
    ("KO.US", "可口可乐", "美股", US_STOCK_MARKET, "KO", ("coca cola", "cocacola", "kkkl")),
    ("PEP.US", "百事可乐", "美股", US_STOCK_MARKET, "PEP", ("pepsi", "pepsico", "bskl")),
    ("MCD.US", "麦当劳", "美股", US_STOCK_MARKET, "MCD", ("mcdonalds", "mdl")),
    ("SBUX.US", "星巴克", "美股", US_STOCK_MARKET, "SBUX", ("starbucks", "xbk")),
    ("V.US", "Visa", "美股", US_STOCK_MARKET, "V", ("维萨", "visa")),
    ("MA.US", "万事达", "美股", US_STOCK_MARKET, "MA", ("mastercard", "wsd")),
    ("BAC.US", "美国银行", "美股", US_STOCK_MARKET, "BAC", ("bank of america", "mgyh")),
    ("MS.US", "摩根士丹利", "美股", US_STOCK_MARKET, "MS", ("morgan stanley", "mgsdl", "大摩")),
    ("C.US", "花旗集团", "美股", US_STOCK_MARKET, "C", ("花旗", "citigroup", "citi", "hqjt")),
    ("UNH.US", "联合健康", "美股", US_STOCK_MARKET, "UNH", ("unitedhealth", "lhjk")),
    ("JNJ.US", "强生", "美股", US_STOCK_MARKET, "JNJ", ("johnson", "qs")),
    ("PFE.US", "辉瑞", "美股", US_STOCK_MARKET, "PFE", ("pfizer", "hr")),
    ("MRK.US", "默沙东", "美股", US_STOCK_MARKET, "MRK", ("merck", "msd")),
    ("ABBV.US", "艾伯维", "美股", US_STOCK_MARKET, "ABBV", ("abbvie", "abw")),
    ("XOM.US", "埃克森美孚", "美股", US_STOCK_MARKET, "XOM", ("exxon", "exxonmobil", "aksmf")),
    ("CVX.US", "雪佛龙", "美股", US_STOCK_MARKET, "CVX", ("chevron", "xfl")),
    ("PG.US", "宝洁", "美股", US_STOCK_MARKET, "PG", ("procter gamble", "bj")),
    ("HD.US", "家得宝", "美股", US_STOCK_MARKET, "HD", ("home depot", "jdb")),
    ("CAT.US", "卡特彼勒", "美股", US_STOCK_MARKET, "CAT", ("caterpillar", "ktbl")),
    ("GE.US", "通用电气", "美股", US_STOCK_MARKET, "GE", ("general electric", "tydq")),
    ("IBM.US", "IBM", "美股", US_STOCK_MARKET, "IBM", ("国际商业机器", "ibm")),
    ("CSCO.US", "思科", "美股", US_STOCK_MARKET, "CSCO", ("cisco", "sk")),
    ("ADBE.US", "Adobe", "美股", US_STOCK_MARKET, "ADBE", ("奥多比", "adobe")),
    ("NOW.US", "ServiceNow", "美股", US_STOCK_MARKET, "NOW", ("servicenow",)),
    ("PANW.US", "派拓网络", "美股", US_STOCK_MARKET, "PANW", ("palo alto", "ptwl")),
    ("CRWD.US", "CrowdStrike", "美股", US_STOCK_MARKET, "CRWD", ("crowdstrike", "众击")),
    ("SNOW.US", "Snowflake", "美股", US_STOCK_MARKET, "SNOW", ("snowflake", "雪花")),
    ("SHOP.US", "Shopify", "美股", US_STOCK_MARKET, "SHOP", ("shopify",)),
    ("SPOT.US", "Spotify", "美股", US_STOCK_MARKET, "SPOT", ("spotify", "声田")),
    ("APP.US", "AppLovin", "美股", US_STOCK_MARKET, "APP", ("applovin",)),
    ("DELL.US", "戴尔科技", "美股", US_STOCK_MARKET, "DELL", ("戴尔", "dell", "dekj")),
    ("ANET.US", "Arista网络", "美股", US_STOCK_MARKET, "ANET", ("arista", "anet")),
    ("MRVL.US", "迈威尔科技", "美股", US_STOCK_MARKET, "MRVL", ("美满电子", "marvell", "mwekj", "mmdz")),
    ("LRCX.US", "泛林集团", "美股", US_STOCK_MARKET, "LRCX", ("lam research", "fljt")),
    ("AMAT.US", "应用材料", "美股", US_STOCK_MARKET, "AMAT", ("applied materials", "yycl")),
    ("KLAC.US", "科磊", "美股", US_STOCK_MARKET, "KLAC", ("kla", "kl")),
    ("TXN.US", "德州仪器", "美股", US_STOCK_MARKET, "TXN", ("texas instruments", "dzyq")),
    ("HOOD.US", "Robinhood", "美股", US_STOCK_MARKET, "HOOD", ("robinhood", "罗宾汉")),
    # --- 热门中概美股 ---
    ("BABA.US", "阿里巴巴", "美股", US_STOCK_MARKET, "BABA", ("阿里", "alibaba", "albb")),
    ("PDD.US", "拼多多", "美股", US_STOCK_MARKET, "PDD", ("pinduoduo", "temu", "pdd")),
    ("JD.US", "京东", "美股", US_STOCK_MARKET, "JD", ("jd.com", "jd")),
    ("BIDU.US", "百度", "美股", US_STOCK_MARKET, "BIDU", ("baidu", "bd")),
    ("NTES.US", "网易", "美股", US_STOCK_MARKET, "NTES", ("netease", "wy")),
    ("NIO.US", "蔚来", "美股", US_STOCK_MARKET, "NIO", ("nio", "wl")),
    ("XPEV.US", "小鹏汽车", "美股", US_STOCK_MARKET, "XPEV", ("小鹏集团", "小鹏", "xpeng", "xpqc")),
    ("LI.US", "理想汽车", "美股", US_STOCK_MARKET, "LI", ("理想", "li auto", "lxqc")),
    ("BILI.US", "哔哩哔哩", "美股", US_STOCK_MARKET, "BILI", ("bilibili", "b站", "blbl")),
    ("FUTU.US", "富途控股", "美股", US_STOCK_MARKET, "FUTU", ("富途", "futu", "ftkg")),
    ("TIGR.US", "老虎证券", "美股", US_STOCK_MARKET, "TIGR", ("tiger", "up fintech", "lhzq")),
    ("TME.US", "腾讯音乐", "美股", US_STOCK_MARKET, "TME", ("tencent music", "txyy")),
    ("TCOM.US", "携程网", "美股", US_STOCK_MARKET, "TCOM", ("携程", "trip.com", "xcw", "xc")),
    ("BEKE.US", "贝壳", "美股", US_STOCK_MARKET, "BEKE", ("ke holdings", "bk")),
    # --- 热门美股 ETF ---
    ("QQQ.US", "纳指100ETF", "美股", US_STOCK_MARKET, "QQQ", ("invesco qqq", "nasdaq100指数etf", "nz100etf")),
    ("SPY.US", "标普500ETF", "美股", US_STOCK_MARKET, "SPY", ("spdr s&p 500", "标普500 etf-spdr", "bp500etf")),
    ("DIA.US", "道指ETF", "美股", US_STOCK_MARKET, "DIA", ("spdr dow jones", "dzetf")),
    ("IWM.US", "罗素2000ETF", "美股", US_STOCK_MARKET, "IWM", ("russell 2000", "ls2000etf")),
    ("SMH.US", "半导体ETF", "美股", US_STOCK_MARKET, "SMH", ("vaneck semiconductor", "bdtetf")),
    ("SOXX.US", "费城半导体ETF", "美股", US_STOCK_MARKET, "SOXX", ("ishares semiconductor", "fcbdtetf")),
    ("SOXL.US", "3倍做多半导体", "美股", US_STOCK_MARKET, "SOXL", ("半导体三倍做多", "direxion semiconductor bull 3x", "3bzdbdt")),
    ("SOXS.US", "3倍做空半导体", "美股", US_STOCK_MARKET, "SOXS", ("半导体三倍做空", "direxion semiconductor bear 3x", "3bzkbdt")),
    ("TQQQ.US", "3倍做多纳指", "美股", US_STOCK_MARKET, "TQQQ", ("nasdaq1003倍做多", "proshares ultrapro qqq", "3bzdnz")),
    ("SQQQ.US", "3倍做空纳指", "美股", US_STOCK_MARKET, "SQQQ", ("nasdaq1003倍做空", "proshares ultrapro short qqq", "3bzknz")),
    ("TLT.US", "20年美债ETF", "美股", US_STOCK_MARKET, "TLT", ("国债20+年债券", "美债etf", "ishares 20+ year treasury", "20nmzetf")),
    ("GLD.US", "黄金ETF", "美股", US_STOCK_MARKET, "GLD", ("金条价格etf", "spdr gold", "hjetf")),
    ("SLV.US", "白银ETF", "美股", US_STOCK_MARKET, "SLV", ("ishares silver", "byetf")),
    ("IBIT.US", "比特币ETF", "美股", US_STOCK_MARKET, "IBIT", ("ishares bitcoin", "bitcoin etf", "btbetf")),
    ("FXI.US", "中国大盘股ETF", "美股", US_STOCK_MARKET, "FXI", ("ishares china large-cap", "zgdpgetf")),
    ("KWEB.US", "中概互联网ETF", "美股", US_STOCK_MARKET, "KWEB", ("kraneshares csi china internet", "zghlwetf")),
    ("YINN.US", "3倍做多富时中国", "美股", US_STOCK_MARKET, "YINN", ("direxion china bull 3x", "3bzdfszg")),
    ("YANG.US", "3倍做空富时中国", "美股", US_STOCK_MARKET, "YANG", ("direxion china bear 3x", "3bzkfszg")),
    # --- 港股龙头 ---
    ("00700.HK", "腾讯控股", "港股", HK_MAIN_MARKET, "00700", ("腾讯", "tencent", "tx", "txkg", "0700", "700")),
    ("09988.HK", "阿里巴巴-W", "港股", HK_MAIN_MARKET, "09988", ("阿里巴巴", "阿里", "alibaba", "albb", "9988")),
    ("03690.HK", "美团-W", "港股", HK_MAIN_MARKET, "03690", ("美团", "meituan", "mt", "3690")),
    ("01810.HK", "小米集团-W", "港股", HK_MAIN_MARKET, "01810", ("小米", "小米集团", "xiaomi", "xm", "xmjt", "1810")),
    ("00981.HK", "中芯国际", "港股", HK_MAIN_MARKET, "00981", ("中芯", "smic", "zxgj", "0981", "981")),
    ("01211.HK", "比亚迪股份", "港股", HK_MAIN_MARKET, "01211", ("比亚迪", "byd", "bydgf", "1211")),
    ("09888.HK", "百度集团-SW", "港股", HK_MAIN_MARKET, "09888", ("百度", "百度集团-w", "baidu", "bd", "bdjt", "9888")),
    ("09618.HK", "京东集团-SW", "港股", HK_MAIN_MARKET, "09618", ("京东", "京东集团", "jd", "jdjt", "9618")),
    ("01024.HK", "快手-W", "港股", HK_MAIN_MARKET, "01024", ("快手", "kuaishou", "ks", "1024")),
    ("09999.HK", "网易-S", "港股", HK_MAIN_MARKET, "09999", ("网易", "netease", "wy", "9999")),
    ("09992.HK", "泡泡玛特", "港股", HK_MAIN_MARKET, "09992", ("pop mart", "popmart", "ppmt", "9992")),
    ("02015.HK", "理想汽车-W", "港股", HK_MAIN_MARKET, "02015", ("理想汽车", "理想", "li auto", "lxqc", "2015")),
    ("09868.HK", "小鹏汽车-W", "港股", HK_MAIN_MARKET, "09868", ("小鹏汽车", "小鹏集团-w", "小鹏", "xpeng", "xpqc", "9868")),
    ("09866.HK", "蔚来-SW", "港股", HK_MAIN_MARKET, "09866", ("蔚来", "nio", "wl", "9866")),
    ("09626.HK", "哔哩哔哩-W", "港股", HK_MAIN_MARKET, "09626", ("哔哩哔哩", "bilibili", "blbl", "9626")),
    ("00388.HK", "香港交易所", "港股", HK_MAIN_MARKET, "00388", ("港交所", "hkex", "xgjys", "gjs", "0388", "388")),
    ("00941.HK", "中国移动", "港股", HK_MAIN_MARKET, "00941", ("china mobile", "zgyd", "0941", "941")),
    ("00883.HK", "中国海洋石油", "港股", HK_MAIN_MARKET, "00883", ("中海油", "cnooc", "zghysy", "zhy", "0883", "883")),
    ("02318.HK", "中国平安", "港股", HK_MAIN_MARKET, "02318", ("平安", "ping an", "zgpa", "2318")),
    ("00005.HK", "汇丰控股", "港股", HK_MAIN_MARKET, "00005", ("汇丰", "hsbc", "hfkg")),
    ("01299.HK", "友邦保险", "港股", HK_MAIN_MARKET, "01299", ("友邦", "aia", "ybbx", "1299")),
    ("01347.HK", "华虹半导体", "港股", HK_MAIN_MARKET, "01347", ("华虹", "huahong", "hhbdt", "1347")),
    ("02899.HK", "紫金矿业", "港股", HK_MAIN_MARKET, "02899", ("zijin", "zjky", "2899")),
    # --- 核心外盘与港股指数 ---
    ("^IXIC", "纳斯达克", "外盘", DEFAULT_INTL_MARKET, "A_IXIC", ("纳指", "纳斯达克综合", "nasdaq", "ixic", "a_ixic", "nsdk", "nz")),
    ("^GSPC", "标普500", "外盘", DEFAULT_INTL_MARKET, "A_SPX", ("标普", "标准普尔500", "s&p 500", "spx", "gspc", "a_spx", "bp500")),
    ("^DJI", "道琼斯", "外盘", DEFAULT_INTL_MARKET, "A_DJI", ("道指", "道琼斯工业", "dow jones", "dji", "a_dji", "dqs", "dz")),
    ("^N225", "日经225", "外盘", DEFAULT_INTL_MARKET, "NK0Y", ("日经", "日经225期指", "nikkei", "n225", "nk0y", "c_nqjp", "rj225")),
    ("^KS11", "韩国KOSPI", "外盘", DEFAULT_INTL_MARKET, "D_NQKR", ("韩国综指", "纳斯达克韩国", "kospi", "ks11", "d_nqkr", "hgkospi")),
    ("NQ=F", "纳指期货", "外盘", DEFAULT_INTL_MARKET, "A_NDX", ("纳斯达克100", "纳指100", "nasdaq 100", "ndx", "a_ndx", "nq", "nzqh")),
    ("A_SOX", "费城半导体", "外盘", DEFAULT_INTL_MARKET, "A_SOX", ("纳指费城半导体", "phlx semiconductor", "sox", "fcbdt")),
    ("A_HXC", "金龙中国指数", "外盘", DEFAULT_INTL_MARKET, "A_HXC", ("纳斯达克中国金龙", "纳指金龙中国指数", "中概金龙", "golden dragon", "hxc", "jlzgzs")),
    ("HSI", "恒生指数", "外盘", HK_INDEX_MARKET, "HSI", ("恒指", "^hsi", "hang seng", "hszs", "hz")),
    ("HZ5017", "恒生科技指数", "外盘", HK_INDEX_MARKET, "HZ5017", ("恒生科技", "恒科", "hstech", "hskj", "hskjzs")),
    ("CNY0", "富时A50期指", "外盘", DEFAULT_INTL_MARKET, "CNY0", ("富时a50", "富时a50期指连续", "a50", "ftse china a50", "fsa50")),
    ("B_DAX", "德国DAX", "外盘", DEFAULT_INTL_MARKET, "B_DAX", ("德国dax指数", "dax", "dgdax")),
)

_PERIOD_ALIASES: Dict[str, str] = {
    "d": "d",
    "day": "d",
    "1d": "d",
    "daily": "d",
    "w": "w",
    "week": "w",
    "1w": "w",
    "weekly": "w",
    "m60": "m60",
    "60m": "m60",
    "60": "m60",
    "m30": "m30",
    "30m": "m30",
    "30": "m30",
    "m15": "m15",
    "15m": "m15",
    "15": "m15",
    "m5": "m5",
    "5m": "m5",
    "5": "m5",
    "m1": "m1",
    "1m": "m1",
    "1": "m1",
}

_PERIOD_ENUM_NAMES: Dict[str, Tuple[str, int]] = {
    "d": ("DAILY", 4),
    "w": ("WEEKLY", 5),
    "m60": ("MIN_60", 3),
    "m30": ("MIN_30", 2),
    "m15": ("MIN_15", 1),
    "m5": ("MIN_5", 0),
    "m1": ("MIN_1", 7),
}


def _clean_text(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).replace("\x00", "")
    if any(ord(ch) < 32 for ch in s):
        s = "".join(ch for ch in s if ord(ch) >= 32)
    return s.strip()


def _clean_name(val: Any) -> str:
    s = _clean_text(val)
    return unicodedata.normalize("NFKC", s).strip() if s else ""


def _kind_for_market(market: int) -> str:
    if market == US_STOCK_MARKET:
        return "美股"
    if market in HK_STOCK_MARKETS:
        return "港股"
    return "外盘"


def _make_search_blob(
    code: str,
    name: str,
    market: int,
    ex_code: str,
    aliases: Sequence[str] = (),
) -> str:
    cl = code.lower()
    el = ex_code.lower()
    nl = name.lower()
    parts: List[str] = [cl, nl, _kind_for_market(market)]
    if el not in cl:
        parts.append(el)
    if "." in el or "-" in el:
        ex_comp = el.replace(".", "").replace("-", "")
        if ex_comp != el:
            parts.append(ex_comp)
    if market == US_STOCK_MARKET:
        parts.append(f"us:{el}")
    elif market in HK_STOCK_MARKETS:
        parts.append(f"hk:{el}")
        if len(el) == 5 and el.startswith("0"):
            parts.append(f"hk:{el[1:]}")
    for al in aliases:
        al_c = _clean_name(al).lower()
        if al_c and al_c not in cl and al_c != nl:
            parts.append(al_c)
    return "\t".join(parts)


_EMPTY_FROZENSET: frozenset[str] = frozenset()
# Tier 0 预索引结构（进程启动即就绪，0ms 瞬时检索）
_SEED_LIST: List[List[Any]] = []
_SEED_BY_CODE: Dict[str, List[Any]] = {}
_SEED_ORDER: Dict[str, int] = {}
_SEED_ALIASES: Dict[str, Tuple[str, ...]] = {}
_SEED_ALIAS_SETS: Dict[str, frozenset[str]] = {}

for _idx, (_scd, _snm, _skind, _smkt, _sex, _sals) in enumerate(_GLOBAL_SEED_RAW):
    _norm_als = tuple(dict.fromkeys(_clean_name(a).lower() for a in _sals if _clean_name(a)))
    _blob = _make_search_blob(_scd, _snm, _smkt, _sex, _norm_als)
    _row: List[Any] = [_scd, _snm, int(_smkt), _sex, _blob]
    _SEED_LIST.append(_row)
    _SEED_BY_CODE[_scd] = _row
    _SEED_ORDER[_scd] = _idx
    _SEED_ALIASES[_scd] = _norm_als
    _SEED_ALIAS_SETS[_scd] = frozenset(_norm_als)

# Tier 1 全量内存目录状态（受 _CATALOG_LOCK 保护）
_CATALOG_LIST: List[List[Any]] = []
_CATALOG_BY_CODE: Dict[str, List[Any]] = {}
_CATALOG_INDEX_SPECS: Dict[str, Dict[str, Any]] = {}
_CATALOG_EXTRA_ALIASES: Dict[str, Tuple[str, ...]] = {}
_CATALOG_LOADED_AT: float = 0.0
_CATALOG_SOURCE: Any = None
_CATALOG_BG_INFLIGHT: bool = False

_DERIV_KEYWORDS: Tuple[str, ...] = (
    "做多",
    "做空",
    "2倍",
    "3倍",
    "1.5倍",
    "两倍",
    "三倍",
    "反向",
    "杠杆",
    "短仓",
    "2x",
    "3x",
    "ultra",
    "direxion",
    "graniteshares",
    "proshares",
)
_DERIV_QUERY_HINTS: Tuple[str, ...] = ("etf", "做多", "做空", "倍", "2x", "3x", "杠杆", "反向", "短仓")


def _parse_us_ticker(decoded: str) -> Optional[str]:
    if decoded.startswith("US:"):
        cand = decoded[3:].strip()
    elif decoded.endswith(".US"):
        cand = decoded[:-3].strip()
    else:
        return None
    if not cand or cand[-1] in "._-" or ".." in cand:
        return None
    if not _US_TICKER_RE.match(cand):
        return None
    if not any("A" <= ch <= "Z" for ch in cand):
        return None
    return cand


def _parse_hk_digits(decoded: str) -> Optional[str]:
    if decoded.startswith("HK:"):
        cand = decoded[3:].strip()
    elif decoded.endswith(".HK"):
        cand = decoded[:-3].strip()
    else:
        return None
    if not _HK_DIGITS_RE.match(cand):
        return None
    digits5 = cand.zfill(5)
    if int(digits5) <= 0:
        return None
    return digits5


def _lookup_symbol_name(canonical: str, fallback_ex_code: str) -> str:
    with _CATALOG_LOCK:
        hit = _CATALOG_BY_CODE.get(canonical)
        if hit is not None and hit[1]:
            return str(hit[1])
    seed = _SEED_BY_CODE.get(canonical)
    if seed is not None and seed[1]:
        return str(seed[1])
    return fallback_ex_code


def resolve_global_index(code: str) -> Optional[Dict[str, Any]]:
    """纯函数：将外盘指数/期货、美股（`.US`/`US:`）、港股（`.HK`）代码归一为标准规格字典。

    支持大小写不敏感与 URL 编码还原（如 ``%5EIXIC`` → ``^IXIC``，``NQ%3DF`` → ``NQ=F``，
    ``US:NVDA`` → ``NVDA.US``，``0700.HK`` → ``00700.HK``）；未命中返回 ``None``。
    """
    if code is None:
        return None
    raw = str(code).strip()
    if not raw:
        return None
    decoded = unquote(raw).strip().upper()
    if not decoded:
        return None

    spec = GLOBAL_INDEX_SPECS.get(decoded)
    if spec is not None:
        return {
            "code": spec["code"],
            "market": int(spec["market"]),
            "ex_code": spec["ex_code"],
            "fallbacks": tuple(spec["fallbacks"]),
            "name": spec["name"],
            "decimals": int(spec["decimals"]),
            "kind": str(spec.get("kind") or "外盘"),
            "is_stock": bool(spec.get("is_stock", False)),
        }

    us_ticker = _parse_us_ticker(decoded)
    if us_ticker is not None:
        canonical = f"{us_ticker}.US"
        return {
            "code": canonical,
            "market": US_STOCK_MARKET,
            "ex_code": us_ticker,
            "fallbacks": (),
            "name": _lookup_symbol_name(canonical, us_ticker),
            "decimals": 2,
            "kind": "美股",
            "is_stock": True,
        }

    hk_digits = _parse_hk_digits(decoded)
    if hk_digits is not None:
        canonical = f"{hk_digits}.HK"
        mkt = HK_GEM_MARKET if hk_digits.startswith("08") else HK_MAIN_MARKET
        return {
            "code": canonical,
            "market": mkt,
            "ex_code": hk_digits,
            "fallbacks": (),
            "name": _lookup_symbol_name(canonical, hk_digits),
            "decimals": 3,
            "kind": "港股",
            "is_stock": True,
        }

    with _CATALOG_LOCK:
        idx_spec = _CATALOG_INDEX_SPECS.get(decoded)
    if idx_spec is not None:
        return {
            "code": idx_spec["code"],
            "market": int(idx_spec["market"]),
            "ex_code": idx_spec["ex_code"],
            "fallbacks": (),
            "name": idx_spec["name"],
            "decimals": 2,
            "kind": "外盘",
            "is_stock": False,
        }
    return None


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _pos_float(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f <= 0.0:
        return None
    return f


def _nonneg_float(v: Any) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(f) or f < 0.0:
        return 0.0
    return f


def _fmt_hhmm(t: Any) -> str:
    if isinstance(t, dt_datetime):
        return f"{t.hour:02d}:{t.minute:02d}"
    if isinstance(t, dt_time):
        return f"{t.hour:02d}:{t.minute:02d}"
    s = str(t or "").strip()
    if len(s) >= 5 and s[2] == ":":
        return s[:5]
    return ""


def _parse_query_date(value: Any) -> Tuple[bool, Optional[dt_date]]:
    """解析 query_date 参数。返回 ``(valid, date_or_none)``。"""
    if value is None:
        return True, None
    if isinstance(value, dt_datetime):
        return True, value.date()
    if isinstance(value, dt_date):
        return True, value
    s = str(value).strip()
    if not s:
        return True, None
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) < 8:
        return False, None
    try:
        y, m, d = int(digits[:4]), int(digits[4:6]), int(digits[6:8])
        return True, dt_date(y, m, d)
    except ValueError:
        return False, None


def _fmt_date8(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dt_datetime):
        return value.strftime("%Y%m%d")
    if isinstance(value, dt_date):
        return value.strftime("%Y%m%d")
    s = str(value).strip()
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) >= 8:
        return digits[:8]
    return ""


def _fmt_bar_time(value: Any, *, intraday: bool) -> str:
    if value is None:
        return ""
    if isinstance(value, dt_datetime):
        return value.strftime("%Y%m%d %H:%M") if intraday else value.strftime("%Y%m%d")
    if isinstance(value, dt_date):
        return f"{value.strftime('%Y%m%d')} 00:00" if intraday else value.strftime("%Y%m%d")
    s = str(value).strip()
    if not s:
        return ""
    if not intraday:
        d8 = _fmt_date8(s)
        return d8 if len(d8) == 8 else ""
    # 兼容 "YYYY-MM-DD HH:MM:SS" / "YYYYMMDD HH:MM" / ISO 格式
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y%m%d %H:%M:%S", "%Y%m%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt_datetime.strptime(s[:19], fmt).strftime("%Y%m%d %H:%M")
        except ValueError:
            continue
    return ""


def _normalize_period(period: Any) -> Optional[str]:
    key = str(period or "").strip().lower()
    return _PERIOD_ALIASES.get(key)


def _resolve_ex_period(canonical_period: str) -> Any:
    enum_name, fallback_int = _PERIOD_ENUM_NAMES[canonical_period]
    try:
        if str(ELTDX_DIR) not in sys.path:
            sys.path.append(str(ELTDX_DIR))
        from eltdx.mac.enums import Period  # noqa: PLC0415

        return getattr(Period, enum_name)
    except Exception:  # noqa: BLE001
        return fallback_int


def _cache_ns(client_factory: Optional[Callable[[float], Any]]) -> Any:
    if client_factory is None:
        return "live"
    try:
        hash(client_factory)
        return ("factory", client_factory)
    except TypeError:
        return ("factory_id", id(client_factory))


def _cache_get(
    store: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]],
    key: Tuple[Any, ...],
    ttl: float,
) -> Optional[Dict[str, Any]]:
    now = time.monotonic()
    with _EX_CACHE_LOCK:
        hit = store.get(key)
        if hit is not None and (now - hit[0]) < ttl:
            return hit[1]
    return None


def _cache_put(
    store: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]],
    key: Tuple[Any, ...],
    value: Dict[str, Any],
) -> None:
    now = time.monotonic()
    with _EX_CACHE_LOCK:
        store[key] = (now, value)
        if len(store) > _EX_CACHE_MAX_ITEMS:
            oldest = min(store, key=lambda k: store[k][0])
            store.pop(oldest, None)


def _remember_latest_day(ns: Any, market: int, ex_code: str, day8: str) -> None:
    if len(day8) == 8 and day8.isdigit():
        with _EX_CACHE_LOCK:
            _LATEST_DAY_MEMO[(ns, int(market), ex_code)] = day8


def _get_latest_day(ns: Any, market: int, ex_code: str) -> str:
    with _EX_CACHE_LOCK:
        return _LATEST_DAY_MEMO.get((ns, int(market), ex_code), "")


def reset_ex_cache() -> None:
    """测试/重置用：清空全部扩展行情内存 TTL 缓存与内存目录快照（不删磁盘缓存）。"""
    global _CATALOG_LOADED_AT, _CATALOG_SOURCE
    with _EX_CACHE_LOCK:
        _KLINE_CACHE.clear()
        _INTRADAY_CACHE.clear()
        _QUOTE_CACHE.clear()
        _LATEST_DAY_MEMO.clear()
    with _CATALOG_LOCK:
        _CATALOG_LIST.clear()
        _CATALOG_BY_CODE.clear()
        _CATALOG_INDEX_SPECS.clear()
        _CATALOG_EXTRA_ALIASES.clear()
        _CATALOG_LOADED_AT = 0.0
        _CATALOG_SOURCE = None


def _default_mac_ex_client(timeout: float) -> Any:
    if str(ELTDX_DIR) not in sys.path:
        sys.path.append(str(ELTDX_DIR))
    from eltdx import MacExClient  # noqa: PLC0415

    return MacExClient(timeout=float(timeout))


def _is_valid_day_chronology(bars: List[Dict[str, Any]]) -> bool:
    """判断同一交易日内的分钟 K 线是否已按真实交易时序排列（含最多一次跨午夜回绕）。"""
    wraps = 0
    for i in range(1, len(bars)):
        prev_hm = bars[i - 1]["t"][9:14]
        curr_hm = bars[i]["t"][9:14]
        if curr_hm > prev_hm:
            continue
        if prev_hm >= "18:00" and curr_hm < "12:00" and wraps == 0:
            wraps += 1
            continue
        return False
    return True


def _normalize_bars_with_meta(
    raw_bars: Sequence[Any],
    *,
    intraday: bool,
    vol_scale: float = 1.0,
) -> Tuple[List[Dict[str, Any]], Optional[float]]:
    scale = float(vol_scale) if vol_scale > 0.0 else 1.0
    if not intraday:
        by_t: Dict[str, Dict[str, Any]] = {}
        fsh_by_t: Dict[str, Optional[float]] = {}
        for b in raw_bars or ():
            t_raw = _attr(b, "datetime")
            if t_raw is None:
                t_raw = _attr(b, "time")
            t_str = _fmt_bar_time(t_raw, intraday=False)
            if not t_str:
                continue
            o = _pos_float(_attr(b, "open", _attr(b, "o")))
            h = _pos_float(_attr(b, "high", _attr(b, "h")))
            lo = _pos_float(_attr(b, "low", _attr(b, "l")))
            c = _pos_float(_attr(b, "close", _attr(b, "c")))
            if o is None or h is None or lo is None or c is None:
                continue
            v_raw = _attr(b, "vol")
            if v_raw is None:
                v_raw = _attr(b, "volume")
            if v_raw is None:
                v_raw = _attr(b, "v")
            by_t[t_str] = {
                "t": t_str,
                "o": o,
                "h": h,
                "l": lo,
                "c": c,
                "v": _nonneg_float(v_raw) * scale,
                "amount": _nonneg_float(_attr(b, "amount")),
            }
            fsh_by_t[t_str] = _pos_float(_attr(b, "float_shares"))
        ordered_keys = sorted(by_t)
        bars_out = [by_t[k] for k in ordered_keys]
        latest_fsh: Optional[float] = None
        for k in reversed(ordered_keys):
            raw_fsh = fsh_by_t.get(k)
            if raw_fsh is not None and raw_fsh > 0.0:
                latest_fsh = float(raw_fsh * 10000.0)
                break
        return bars_out, latest_fsh

    # 分钟线：外盘存在跨午夜交易日（如美股 20261211 23:30 -> 20261211 00:30..05:00、
    # 日经 20261214 15:55..23:55 -> 20261214 00:55..08:10），不能对日内 HH:MM 做字典序硬排。
    # 跨日按交易日升序；同日内保留 eltdx 真实跨午夜交易时序（仅在非跨午夜乱序时回退排序）。
    by_day: Dict[str, List[Dict[str, Any]]] = {}
    day_idx: Dict[str, Dict[str, int]] = {}
    fsh_by_t_min: Dict[str, Optional[float]] = {}
    for b in raw_bars or ():
        t_raw = _attr(b, "datetime")
        if t_raw is None:
            t_raw = _attr(b, "time")
        t_str = _fmt_bar_time(t_raw, intraday=True)
        if not t_str or len(t_str) < 14:
            continue
        o = _pos_float(_attr(b, "open", _attr(b, "o")))
        h = _pos_float(_attr(b, "high", _attr(b, "h")))
        lo = _pos_float(_attr(b, "low", _attr(b, "l")))
        c = _pos_float(_attr(b, "close", _attr(b, "c")))
        if o is None or h is None or lo is None or c is None:
            continue
        v_raw = _attr(b, "vol")
        if v_raw is None:
            v_raw = _attr(b, "volume")
        if v_raw is None:
            v_raw = _attr(b, "v")
        rec = {
            "t": t_str,
            "o": o,
            "h": h,
            "l": lo,
            "c": c,
            "v": _nonneg_float(v_raw) * scale,
            "amount": _nonneg_float(_attr(b, "amount")),
        }
        fsh_by_t_min[t_str] = _pos_float(_attr(b, "float_shares"))
        day8 = t_str[:8]
        grp = by_day.setdefault(day8, [])
        idx_map = day_idx.setdefault(day8, {})
        if t_str in idx_map:
            grp[idx_map[t_str]] = rec
        else:
            idx_map[t_str] = len(grp)
            grp.append(rec)

    out: List[Dict[str, Any]] = []
    for day8 in sorted(by_day):
        grp = by_day[day8]
        if len(grp) > 1 and not _is_valid_day_chronology(grp):
            grp.sort(key=lambda item: item["t"])
        out.extend(grp)
    latest_fsh_min: Optional[float] = None
    for item in reversed(out):
        raw_fsh = fsh_by_t_min.get(item["t"])
        if raw_fsh is not None and raw_fsh > 0.0:
            latest_fsh_min = float(raw_fsh * 10000.0)
            break
    return out, latest_fsh_min


def _normalize_bars(
    raw_bars: Sequence[Any],
    *,
    intraday: bool,
    vol_scale: float = 1.0,
) -> List[Dict[str, Any]]:
    bars, _ = _normalize_bars_with_meta(raw_bars, intraday=intraday, vol_scale=vol_scale)
    return bars


def _fetch_kline_pages(
    client: Any,
    market: int,
    ex_code: str,
    ex_period: Any,
    *,
    start: int,
    count: int,
) -> List[Any]:
    if count <= _EX_KLINE_PAGE_MAX:
        return list(
            client.goods_kline(
                int(market),
                ex_code,
                period=ex_period,
                start=int(start),
                count=int(count),
            )
            or ()
        )
    # start=0 是最新页、start=700 是更旧页；翻页拼合时逆序拼回（旧页在前、新页在后）
    pages: List[List[Any]] = []
    offset = int(start)
    remaining = int(count)
    while remaining > 0:
        take = min(_EX_KLINE_PAGE_MAX, remaining)
        chunk = list(
            client.goods_kline(
                int(market),
                ex_code,
                period=ex_period,
                start=offset,
                count=take,
            )
            or ()
        )
        if not chunk:
            break
        pages.append(chunk)
        if len(chunk) < take:
            break
        offset += take
        remaining -= take
    out: List[Any] = []
    for chunk in reversed(pages):
        out.extend(chunk)
    return out


def _clone_kline_payload(
    cached: Dict[str, Any],
    spec: Dict[str, Any],
    period: str,
) -> Dict[str, Any]:
    fsh = cached.get("float_shares")
    return {
        "ok": bool(cached.get("ok")),
        "code": spec["code"],
        "ex_code": str(cached.get("ex_code") or spec["ex_code"]),
        "name": spec["name"],
        "period": period,
        "bars": [dict(b) for b in (cached.get("bars") or ())],
        "float_shares": float(fsh) if fsh is not None else None,
    }


def global_ex_kline(
    code: str,
    *,
    period: str = "d",
    count: int = 240,
    start: int = 0,
    timeout: float = DEFAULT_EX_KLINE_TIMEOUT_S,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Any]:
    """通过独立 7727 扩展通道获取外盘/美股/港股 7 周期 K 线（30s TTL 缓存 + 量纲与流通股归一）。"""
    spec = resolve_global_index(code)
    norm_p = _normalize_period(period)
    if spec is None or norm_p is None:
        return {
            "ok": False,
            "code": spec["code"] if spec else str(code or "").strip(),
            "ex_code": spec["ex_code"] if spec else "",
            "name": spec["name"] if spec else "",
            "period": norm_p or str(period or "").strip().lower(),
            "bars": [],
            "float_shares": None,
        }

    try:
        req_count = max(1, int(count))
        req_start = max(0, int(start))
    except (TypeError, ValueError):
        return {
            "ok": False,
            "code": spec["code"],
            "ex_code": spec["ex_code"],
            "name": spec["name"],
            "period": norm_p,
            "bars": [],
            "float_shares": None,
        }

    ns = _cache_ns(client_factory)
    market = int(spec["market"])
    vol_scale = 100.0 if market in HK_STOCK_MARKETS else 1.0
    cache_key = (ns, market, spec["ex_code"], spec["fallbacks"], norm_p, req_start, req_count)

    hit = _cache_get(_KLINE_CACHE, cache_key, EX_KLINE_TTL_S)
    if hit is not None:
        return _clone_kline_payload(hit, spec, norm_p)

    factory = client_factory or _default_mac_ex_client
    ex_period = _resolve_ex_period(norm_p)
    intraday = norm_p not in ("d", "w")
    candidates = (spec["ex_code"], *spec["fallbacks"])

    with _EX_LOCK:
        hit = _cache_get(_KLINE_CACHE, cache_key, EX_KLINE_TTL_S)
        if hit is not None:
            return _clone_kline_payload(hit, spec, norm_p)

        used_ex = spec["ex_code"]
        bars: List[Dict[str, Any]] = []
        float_shares: Optional[float] = None
        try:
            with factory(float(timeout)) as client:
                for cand_ex in candidates:
                    try:
                        raw = _fetch_kline_pages(
                            client,
                            market,
                            cand_ex,
                            ex_period,
                            start=req_start,
                            count=req_count,
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.debug(
                            "MacExClient goods_kline(%s, %s, %s) failed: %s",
                            market,
                            cand_ex,
                            norm_p,
                            exc,
                        )
                        continue
                    parsed, parsed_fsh = _normalize_bars_with_meta(
                        raw,
                        intraday=intraday,
                        vol_scale=vol_scale,
                    )
                    if parsed:
                        used_ex = cand_ex
                        bars = parsed
                        float_shares = parsed_fsh
                        break
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient kline session failed: %s", exc)
            return {
                "ok": False,
                "code": spec["code"],
                "ex_code": spec["ex_code"],
                "name": spec["name"],
                "period": norm_p,
                "bars": [],
                "float_shares": None,
            }

        payload = {
            "ok": bool(bars),
            "ex_code": used_ex,
            "bars": bars,
            "float_shares": float_shares,
        }
        if bars:
            _cache_put(_KLINE_CACHE, cache_key, payload)
            if norm_p == "d" and req_start == 0:
                _remember_latest_day(ns, market, used_ex, bars[-1]["t"][:8])

    return _clone_kline_payload(payload, spec, norm_p)


def _call_tick_chart(client: Any, market: int, ex_code: str, dt_q: Optional[dt_date]) -> Any:
    try:
        return client.goods_tick_chart(int(market), ex_code, query_date=dt_q)
    except TypeError:
        if dt_q is None:
            return client.goods_tick_chart(int(market), ex_code)
        raise


def _clone_intraday_payload(cached: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": bool(cached.get("ok")),
        "code": spec["code"],
        "ex_code": str(cached.get("ex_code") or spec["ex_code"]),
        "name": spec["name"],
        "date": str(cached.get("date") or ""),
        "prev_close": cached.get("prev_close"),
        "last_price": cached.get("last_price"),
        "slots": list(cached.get("slots") or ()),
        "points": [dict(pt) for pt in (cached.get("points") or ())],
    }


def global_ex_intraday(
    code: str,
    *,
    query_date: Optional[Any] = None,
    timeout: float = DEFAULT_EX_KLINE_TIMEOUT_S,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Any]:
    """通过独立 7727 扩展通道获取外盘单日/历史分时（支持跨午夜时段，15s TTL 缓存）。"""
    spec = resolve_global_index(code)
    valid_dt, dt_q = _parse_query_date(query_date)
    if spec is None or not valid_dt:
        return {
            "ok": False,
            "code": spec["code"] if spec else str(code or "").strip(),
            "ex_code": spec["ex_code"] if spec else "",
            "name": spec["name"] if spec else "",
            "date": dt_q.strftime("%Y%m%d") if dt_q else "",
            "prev_close": None,
            "last_price": None,
            "slots": [],
            "points": [],
        }

    ns = _cache_ns(client_factory)
    market = int(spec["market"])
    qdate_key = dt_q.strftime("%Y%m%d") if dt_q else "latest"
    cache_key = (ns, market, spec["ex_code"], spec["fallbacks"], qdate_key)

    hit = _cache_get(_INTRADAY_CACHE, cache_key, EX_INTRADAY_TTL_S)
    if hit is not None:
        return _clone_intraday_payload(hit, spec)

    factory = client_factory or _default_mac_ex_client
    candidates = (spec["ex_code"], *spec["fallbacks"])

    with _EX_LOCK:
        hit = _cache_get(_INTRADAY_CACHE, cache_key, EX_INTRADAY_TTL_S)
        if hit is not None:
            return _clone_intraday_payload(hit, spec)

        used_ex = spec["ex_code"]
        slots: List[str] = []
        points: List[Dict[str, Any]] = []
        prev_close: Optional[float] = None
        last_price: Optional[float] = None
        day8 = dt_q.strftime("%Y%m%d") if dt_q else ""

        try:
            with factory(float(timeout)) as client:
                for cand_ex in candidates:
                    try:
                        tc = _call_tick_chart(client, market, cand_ex, dt_q)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug(
                            "MacExClient goods_tick_chart(%s, %s, %s) failed: %s",
                            market,
                            cand_ex,
                            qdate_key,
                            exc,
                        )
                        continue
                    if tc is None:
                        continue

                    raw_charts = _attr(tc, "charts") or ()
                    cand_slots: List[str] = []
                    cand_points: List[Dict[str, Any]] = []
                    slot_idx: Dict[str, int] = {}
                    for pt in raw_charts:
                        hm = _fmt_hhmm(_attr(pt, "time"))
                        px = _pos_float(_attr(pt, "price"))
                        if px is None:
                            px = _pos_float(_attr(pt, "close"))
                        if not hm or px is None:
                            continue
                        avg_val = _pos_float(_attr(pt, "avg"))
                        vol_raw = _attr(pt, "vol")
                        if vol_raw is None:
                            vol_raw = _attr(pt, "volume")
                        vol_val = _nonneg_float(vol_raw)
                        amt_val = _nonneg_float(_attr(pt, "amount"))
                        rec = {
                            "t": hm,
                            "close": px,
                            "avg": avg_val,
                            "volume": vol_val,
                            "amount": amt_val,
                        }
                        if hm in slot_idx:
                            cand_points[slot_idx[hm]] = rec
                        else:
                            slot_idx[hm] = len(cand_points)
                            cand_slots.append(hm)
                            cand_points.append(rec)

                    if not cand_points:
                        continue

                    used_ex = cand_ex
                    slots = cand_slots
                    points = cand_points
                    prev_close = _pos_float(_attr(tc, "pre_close"))
                    last_price = _pos_float(_attr(tc, "close"))
                    if last_price is None:
                        last_price = points[-1]["close"]
                    if not day8:
                        day8 = (
                            _fmt_date8(_attr(tc, "date"))
                            or _get_latest_day(ns, market, used_ex)
                            or dt_date.today().strftime("%Y%m%d")
                        )
                    break
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient intraday session failed: %s", exc)
            return {
                "ok": False,
                "code": spec["code"],
                "ex_code": spec["ex_code"],
                "name": spec["name"],
                "date": day8,
                "prev_close": None,
                "last_price": None,
                "slots": [],
                "points": [],
            }

        payload = {
            "ok": bool(points),
            "ex_code": used_ex,
            "date": day8,
            "prev_close": prev_close,
            "last_price": last_price,
            "slots": slots,
            "points": points,
        }
        if points:
            _cache_put(_INTRADAY_CACHE, cache_key, payload)

    return _clone_intraday_payload(payload, spec)


def _iso_from_day8(day8: str) -> str:
    if len(day8) == 8 and day8.isdigit():
        return f"{day8[:4]}-{day8[4:6]}-{day8[6:8]}"
    return ""


def _clone_quote_entry(cached: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "code": spec["code"],
        "ex_code": str(cached["ex_code"]),
        "name": spec["name"],
        "price": float(cached["price"]),
        "prev_close": float(cached["prev_close"]),
        "change_pct": float(cached["change_pct"]),
        "open": cached.get("open"),
        "high": cached.get("high"),
        "low": cached.get("low"),
        "asof": str(cached["asof"]),
        "source": "eltdx:ex",
    }


def _extract_quote_from_record(q: Any) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float], Optional[float], str]:
    if q is None:
        return None, None, None, None, None, ""
    fields = _attr(q, "fields")
    fields = fields if isinstance(fields, dict) else {}
    close = _pos_float(fields.get("close", _attr(q, "close")))
    pre_close = _pos_float(fields.get("pre_close", _attr(q, "pre_close")))
    op = _pos_float(fields.get("open", _attr(q, "open")))
    hi = _pos_float(fields.get("high", _attr(q, "high")))
    lo = _pos_float(fields.get("low", _attr(q, "low")))
    asof8 = _fmt_date8(fields.get("date", _attr(q, "date")))
    return close, pre_close, op, hi, lo, asof8


def global_ex_quote(
    codes: Sequence[str],
    *,
    timeout: float = DEFAULT_EX_TIMEOUT_S,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    """通过独立 7727 扩展通道批量拉取外盘报价（缺字段自动用日线兜底，15s TTL 缓存）。"""
    if isinstance(codes, str):
        raw_codes: Sequence[str] = (codes,)
    else:
        raw_codes = codes or ()

    resolved_specs: List[Dict[str, Any]] = []
    seen_canonical: set[str] = set()
    for raw in raw_codes:
        sp = resolve_global_index(raw)
        if sp is None or sp["code"] in seen_canonical:
            continue
        seen_canonical.add(sp["code"])
        resolved_specs.append(sp)

    if not resolved_specs:
        return {}

    ns = _cache_ns(client_factory)
    out: Dict[str, Dict[str, Any]] = {}
    pending: List[Dict[str, Any]] = []

    for sp in resolved_specs:
        ckey = (ns, int(sp["market"]), sp["ex_code"], sp["fallbacks"])
        hit = _cache_get(_QUOTE_CACHE, ckey, EX_QUOTE_TTL_S)
        if hit is not None:
            out[sp["code"]] = _clone_quote_entry(hit, sp)
        else:
            pending.append(sp)

    if not pending:
        return out

    factory = client_factory or _default_mac_ex_client
    daily_period = _resolve_ex_period("d")

    with _EX_LOCK:
        still_pending: List[Dict[str, Any]] = []
        for sp in pending:
            ckey = (ns, int(sp["market"]), sp["ex_code"], sp["fallbacks"])
            hit = _cache_get(_QUOTE_CACHE, ckey, EX_QUOTE_TTL_S)
            if hit is not None:
                out[sp["code"]] = _clone_quote_entry(hit, sp)
            else:
                still_pending.append(sp)

        if not still_pending:
            return out

        try:
            with factory(float(timeout)) as client:
                # 批量拉取主代码报价（按 (market, ex_code) 去重）
                primary_pairs: List[Tuple[int, str]] = []
                seen_pairs: set[Tuple[int, str]] = set()
                for sp in still_pending:
                    pair = (int(sp["market"]), sp["ex_code"])
                    if pair not in seen_pairs:
                        seen_pairs.add(pair)
                        primary_pairs.append(pair)

                quote_map: Dict[Tuple[int, str], Any] = {}
                try:
                    qs = client.goods_quotes(primary_pairs) or ()
                    for q in qs:
                        qm = _attr(q, "market")
                        qc = str(_attr(q, "code") or "").strip()
                        if qc:
                            m_int = int(qm) if qm is not None else DEFAULT_INTL_MARKET
                            quote_map[(m_int, qc)] = q
                except Exception as exc:  # noqa: BLE001
                    logger.debug("MacExClient goods_quotes batch failed: %s", exc)

                # 单次会话内复用日线兜底结果，避免 ^IXIC / A_IXIC 重复拉取
                kline_memo: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}

                def _daily2(mkt: int, ex_cd: str) -> List[Dict[str, Any]]:
                    k = (mkt, ex_cd)
                    if k in kline_memo:
                        return kline_memo[k]
                    try:
                        raw_bars = client.goods_kline(mkt, ex_cd, period=daily_period, start=0, count=2)
                        parsed = _normalize_bars(raw_bars or (), intraday=False)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("MacExClient goods_kline fallback(%s, %s) failed: %s", mkt, ex_cd, exc)
                        parsed = []
                    kline_memo[k] = parsed
                    if parsed:
                        _remember_latest_day(ns, mkt, ex_cd, parsed[-1]["t"][:8])
                    return parsed

                for sp in still_pending:
                    mkt = int(sp["market"])
                    ckey = (ns, mkt, sp["ex_code"], sp["fallbacks"])
                    cached_now = _cache_get(_QUOTE_CACHE, ckey, EX_QUOTE_TTL_S)
                    if cached_now is not None:
                        out[sp["code"]] = _clone_quote_entry(cached_now, sp)
                        continue

                    candidates = (sp["ex_code"], *sp["fallbacks"])
                    entry: Optional[Dict[str, Any]] = None
                    for idx, cand_ex in enumerate(candidates):
                        q_rec = quote_map.get((mkt, cand_ex))
                        if q_rec is None and idx > 0:
                            try:
                                fb_qs = client.goods_quotes([(mkt, cand_ex)]) or ()
                                for q in fb_qs:
                                    qc = str(_attr(q, "code") or "").strip()
                                    if qc == cand_ex:
                                        q_rec = q
                                        quote_map[(mkt, cand_ex)] = q
                                        break
                            except Exception as exc:  # noqa: BLE001
                                logger.debug("MacExClient goods_quotes fallback(%s, %s) failed: %s", mkt, cand_ex, exc)

                        close, pre_close, op, hi, lo, asof8 = _extract_quote_from_record(q_rec)

                        if close is None or pre_close is None:
                            bars2 = _daily2(mkt, cand_ex)
                            if bars2:
                                last_b = bars2[-1]
                                if close is None:
                                    close = last_b["c"]
                                if op is None:
                                    op = last_b["o"]
                                if hi is None:
                                    hi = last_b["h"]
                                if lo is None:
                                    lo = last_b["l"]
                                if not asof8:
                                    asof8 = last_b["t"][:8]
                                if pre_close is None and len(bars2) >= 2:
                                    pre_close = bars2[-2]["c"]

                        if close is not None and pre_close is not None:
                            if not asof8:
                                asof8 = _get_latest_day(ns, mkt, cand_ex)
                            asof_iso = _iso_from_day8(asof8) or dt_date.today().strftime("%Y-%m-%d")
                            chg_pct = round((close - pre_close) / pre_close * 100.0, 4)
                            entry = {
                                "ex_code": cand_ex,
                                "price": close,
                                "prev_close": pre_close,
                                "change_pct": chg_pct,
                                "open": op,
                                "high": hi,
                                "low": lo,
                                "asof": asof_iso,
                            }
                            break

                    if entry is not None:
                        _cache_put(_QUOTE_CACHE, ckey, entry)
                        out[sp["code"]] = _clone_quote_entry(entry, sp)
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient quote session failed: %s", exc)

    return out


def global_ex_ticks(
    codes: Sequence[str] = DEFAULT_INTL_CODES,
    *,
    market: int = DEFAULT_INTL_MARKET,
    timeout: float = DEFAULT_EX_TIMEOUT_S,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    """通过独立 7727 扩展行情通道批量拉取国际指数报价与分时曲线。

    返回 ``{code: {ok, code, name, pre_close, last_price, points, n_pts}}``；
    传输失败或扩展通道不可用时返回 ``{}``，绝不阻塞或影响 A 股 7709 通道。
    """
    code_list = [str(c).strip() for c in codes if str(c or "").strip()]
    if not code_list:
        return {}

    factory = client_factory or _default_mac_ex_client
    out: Dict[str, Dict[str, Any]] = {}

    with _EX_LOCK:
        try:
            with factory(float(timeout)) as client:
                quote_map: Dict[str, Any] = {}
                try:
                    qs = client.goods_quotes([(int(market), cd) for cd in code_list]) or []
                    for q in qs:
                        qcode = str(getattr(q, "code", "") or "").strip()
                        if qcode:
                            quote_map[qcode] = q
                except Exception as exc:  # noqa: BLE001
                    logger.debug("MacExClient goods_quotes failed: %s", exc)

                for cd in code_list:
                    try:
                        tc = client.goods_tick_chart(int(market), cd)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("MacExClient tick_chart(%s) failed: %s", cd, exc)
                        continue
                    if tc is None:
                        continue

                    q = quote_map.get(cd)
                    q_fields = getattr(q, "fields", None) if q is not None else None
                    q_fields = q_fields if isinstance(q_fields, dict) else {}

                    pre_close = (
                        _pos_float(getattr(tc, "pre_close", None))
                        or _pos_float(q_fields.get("pre_close"))
                    )
                    last_price = (
                        _pos_float(getattr(tc, "close", None))
                        or _pos_float(q_fields.get("close"))
                    )
                    name = str(getattr(tc, "name", "") or (getattr(q, "name", "") if q is not None else "") or cd)

                    raw_charts = getattr(tc, "charts", None) or []
                    points: List[Dict[str, Any]] = []
                    for pt in raw_charts:
                        hm = _fmt_hhmm(getattr(pt, "time", None))
                        px = _pos_float(getattr(pt, "price", None))
                        if hm and px is not None:
                            points.append({"t": hm, "price": px})

                    if last_price is None and points:
                        last_price = points[-1]["price"]

                    out[cd] = {
                        "ok": bool(points and pre_close),
                        "code": cd,
                        "name": name,
                        "pre_close": pre_close,
                        "last_price": last_price,
                        "points": points,
                        "n_pts": len(points),
                    }
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient session failed: %s", exc)
            return {}

    return out


# ---------------------------------------------------------------- 双层零等待全域外盘搜索引擎


def _catalog_cache_path() -> Path:
    if _CATALOG_CACHE_PATH is not None:
        return Path(_CATALOG_CACHE_PATH)
    base = getattr(_paths_mod, "DATA_V2", None) or _paths_mod.OUT_DIR
    return Path(base) / "cache" / "global_ex_catalog_v1.json"


def _is_custom_cache_path() -> bool:
    return (
        _CATALOG_CACHE_PATH is not None
        or hasattr(_paths_mod, "DATA_V2")
        or _paths_mod.OUT_DIR != _DEFAULT_OUT_DIR
    )


def _canonicalize_catalog_item(
    market: int,
    raw_code: Any,
    raw_name: Any,
) -> Optional[Tuple[List[Any], Tuple[str, ...]]]:
    mkt = int(market)
    ex_code = _clean_text(raw_code).upper()
    cat_name = _clean_name(raw_name)
    if not ex_code:
        return None

    if mkt == US_STOCK_MARKET:
        if (
            ex_code[-1] in "._-"
            or ".." in ex_code
            or not _US_TICKER_RE.match(ex_code)
            or not any("A" <= ch <= "Z" for ch in ex_code)
        ):
            return None
        canonical = f"{ex_code}.US"
    elif mkt in HK_STOCK_MARKETS:
        if not (len(ex_code) == 5 and ex_code.isdigit() and int(ex_code) > 0):
            return None
        mkt = HK_GEM_MARKET if ex_code.startswith("08") else HK_MAIN_MARKET
        canonical = f"{ex_code}.HK"
    elif mkt in (DEFAULT_INTL_MARKET, HK_INDEX_MARKET):
        canonical = _EX_PAIR_TO_CANONICAL.get((mkt, ex_code), ex_code)
    else:
        return None

    extra_als: List[str] = []
    if canonical in GLOBAL_INDEX_SPECS:
        sp = GLOBAL_INDEX_SPECS[canonical]
        display_name = str(sp["name"])
        ex_out = str(sp["ex_code"])
        mkt = int(sp["market"])
        if cat_name and cat_name.lower() != display_name.lower():
            extra_als.append(cat_name.lower())
        if ex_code.lower() != ex_out.lower():
            extra_als.append(ex_code.lower())
    else:
        seed_row = _SEED_BY_CODE.get(canonical)
        display_name = cat_name or (str(seed_row[1]) if seed_row else ex_code)
        ex_out = ex_code
        if seed_row is not None and seed_row[1]:
            seed_nm = str(seed_row[1])
            if seed_nm.lower() != display_name.lower():
                extra_als.append(seed_nm.lower())

    merged_als = tuple(
        dict.fromkeys([*_SEED_ALIASES.get(canonical, ()), *extra_als])
    )
    blob = _make_search_blob(canonical, display_name, mkt, ex_out, merged_als)
    return ([canonical, display_name, mkt, ex_out, blob], merged_als)


def _install_catalog(
    rows: Sequence[List[Any]],
    extra_aliases: Dict[str, Tuple[str, ...]],
    source_tag: Any,
    *,
    already_merged: bool = False,
) -> int:
    global _CATALOG_LOADED_AT, _CATALOG_SOURCE
    if already_merged:
        ordered = list(rows)
        by_code = {r[0]: r for r in ordered}
    else:
        by_code = {}
        ordered = []
        for row in rows:
            cd = str(row[0])
            if cd not in by_code:
                by_code[cd] = row
                ordered.append(row)
        # 确保 Tier 0 内置种子始终合入内存目录（即使部分模拟目录未枚举全量市场）
        for seed_row in _SEED_LIST:
            cd = str(seed_row[0])
            if cd not in by_code:
                by_code[cd] = seed_row
                ordered.append(seed_row)

    idx_specs: Dict[str, Dict[str, Any]] = {}
    for row in ordered:
        mkt = row[2]
        if mkt in (DEFAULT_INTL_MARKET, HK_INDEX_MARKET):
            cd_up = str(row[0]).upper()
            if cd_up not in GLOBAL_INDEX_SPECS:
                idx_specs[cd_up] = {
                    "code": str(row[0]),
                    "market": int(mkt),
                    "ex_code": str(row[3]),
                    "name": str(row[1]),
                }

    with _CATALOG_LOCK:
        _CATALOG_LIST[:] = ordered
        _CATALOG_BY_CODE.clear()
        _CATALOG_BY_CODE.update(by_code)
        _CATALOG_INDEX_SPECS.clear()
        _CATALOG_INDEX_SPECS.update(idx_specs)
        _CATALOG_EXTRA_ALIASES.clear()
        _CATALOG_EXTRA_ALIASES.update(extra_aliases)
        _CATALOG_LOADED_AT = time.monotonic()
        _CATALOG_SOURCE = source_tag
    return len(ordered)


def _load_catalog_from_disk(cache_path: Path, source_tag: Any) -> Optional[int]:
    try:
        if not cache_path.is_file():
            return None
        raw_bytes = cache_path.read_bytes()
        if b"\x00" in raw_bytes:
            raw_bytes = raw_bytes.replace(b"\x00", b"")
        doc = json.loads(raw_bytes)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Read global ex catalog cache failed (%s): %s", cache_path, exc)
        return None

    if not isinstance(doc, dict):
        return None
    try:
        updated_at = float(doc.get("updated_at") or 0.0)
    except (TypeError, ValueError):
        return None
    if updated_at <= 0.0 or (time.time() - updated_at) >= EX_CATALOG_TTL_S:
        return None

    raw_items = doc.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        return None

    first = raw_items[0]
    extra_aliases: Dict[str, Tuple[str, ...]] = {}
    # 极速快路径：5 元组预索引格式 [code, name, market, ex_code, blob]（全量 17k 载入 ~8ms）
    if isinstance(first, list) and len(first) == 5:
        by_seed_check = {r[0]: r[1] for r in raw_items if r[0] in _SEED_BY_CODE}
        for scd, seed_row in _SEED_BY_CODE.items():
            base_als = _SEED_ALIASES.get(scd, ())
            cur_nm = str(by_seed_check.get(scd, "")).lower()
            seed_nm = str(seed_row[1]).lower()
            if cur_nm and seed_nm and seed_nm != cur_nm:
                extra_aliases[scd] = tuple(dict.fromkeys([*base_als, seed_nm]))
            else:
                extra_aliases[scd] = base_als
        has_all_seeds = len(by_seed_check) == len(_SEED_BY_CODE)
        return _install_catalog(raw_items, extra_aliases, source_tag, already_merged=has_all_seeds)

    # 兼容路径：4 元组 [code, name, market, ex_code] 或 dict 条目
    parsed_rows: List[List[Any]] = []
    for it in raw_items:
        if isinstance(it, (list, tuple)) and len(it) >= 4:
            mkt = int(it[2])
            ex_cd = it[3]
            nm = it[1]
        elif isinstance(it, dict):
            mkt = int(it.get("market") or US_STOCK_MARKET)
            ex_cd = it.get("ex_code") or str(it.get("code") or "").split(".")[0]
            nm = it.get("name") or ex_cd
        else:
            continue
        res = _canonicalize_catalog_item(mkt, ex_cd, nm)
        if res is not None:
            row, als = res
            parsed_rows.append(row)
            if als and als != _SEED_ALIASES.get(row[0], ()):
                extra_aliases[row[0]] = als
    if not parsed_rows:
        return None
    return _install_catalog(parsed_rows, extra_aliases, source_tag)


def _save_catalog_to_disk(cache_path: Path, rows: Sequence[List[Any]]) -> None:
    tmp_path: Optional[Path] = None
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = cache_path.with_name(
            f"{cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        doc = {
            "version": 1,
            "updated_at": round(time.time(), 3),
            "count": len(rows),
            "items": list(rows),
        }
        payload_str = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        if "\x00" in payload_str:
            payload_str = payload_str.replace("\x00", "")
        tmp_path.write_text(payload_str, encoding="utf-8")
        os.replace(tmp_path, cache_path)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Write global ex catalog cache failed (%s): %s", cache_path, exc)
        if tmp_path is not None:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass


def _fetch_catalog_from_client(
    factory: Callable[[float], Any],
    timeout: float,
) -> Optional[Tuple[List[List[Any]], Dict[str, Tuple[str, ...]]]]:
    by_code: Dict[str, List[Any]] = {}
    ordered: List[List[Any]] = []
    extra_aliases: Dict[str, Tuple[str, ...]] = {}
    page_sz = max(1, int(_CATALOG_FETCH_PAGE))

    try:
        with factory(float(timeout)) as client:
            for mkt in CATALOG_MARKETS:
                offset = 0
                while True:
                    try:
                        batch = list(
                            client.instruments(int(mkt), start=offset, count=page_sz) or ()
                        )
                    except TypeError:
                        try:
                            batch = list(client.instruments(int(mkt)) or ())
                        except Exception as exc:  # noqa: BLE001
                            logger.debug("MacExClient instruments(%s) failed: %s", mkt, exc)
                            batch = []
                        offset = -1
                    except Exception as exc:  # noqa: BLE001
                        logger.debug(
                            "MacExClient instruments(%s, start=%s) failed: %s",
                            mkt,
                            offset,
                            exc,
                        )
                        break

                    if not batch:
                        break
                    for item in batch:
                        raw_cd = _attr(item, "code")
                        raw_nm = _attr(item, "name")
                        item_mkt = _attr(item, "market")
                        eff_mkt = int(item_mkt) if item_mkt is not None else int(mkt)
                        res = _canonicalize_catalog_item(eff_mkt, raw_cd, raw_nm)
                        if res is None:
                            continue
                        row, als = res
                        cd = row[0]
                        if cd not in by_code:
                            by_code[cd] = row
                            ordered.append(row)
                            if als and als != _SEED_ALIASES.get(cd, ()):
                                extra_aliases[cd] = als
                        elif als:
                            prev_als = extra_aliases.get(cd) or _SEED_ALIASES.get(cd, ())
                            merged = tuple(dict.fromkeys([*prev_als, *als]))
                            if merged != prev_als:
                                extra_aliases[cd] = merged
                                by_code[cd][4] = _make_search_blob(
                                    by_code[cd][0],
                                    by_code[cd][1],
                                    int(by_code[cd][2]),
                                    by_code[cd][3],
                                    merged,
                                )

                    if offset < 0 or len(batch) < page_sz:
                        break
                    offset += len(batch)
    except Exception as exc:  # noqa: BLE001
        logger.debug("MacExClient catalog session failed: %s", exc)
        return None

    if not ordered:
        return None
    return ordered, extra_aliases


def warm_global_catalog(
    *,
    blocking: bool = False,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> int:
    """加载或预热全量 ~17,000 外盘标的目录（74 美股 + 31/48 港股 + 12/27 指数）。

    - 磁盘缓存（24h TTL）命中时 `<20ms` 载入内存并返回条数；
    - 未命中且 `blocking=False` 时启动单飞 `daemon=True` 后台线程异步拉取写盘，绝不阻塞当前请求；
    - `PYTEST_CURRENT_TEST` 环境下若未显式传 `client_factory` 且 `blocking=False`，不启动真实网络后台线程。
    """
    global _CATALOG_BG_INFLIGHT
    ns = _cache_ns(client_factory)
    use_disk = (client_factory is None) or _is_custom_cache_path()
    cache_path = _catalog_cache_path()
    source_tag = (ns, str(cache_path) if use_disk else "mem")

    with _CATALOG_LOCK:
        if (
            _CATALOG_LIST
            and _CATALOG_SOURCE == source_tag
            and (time.monotonic() - _CATALOG_LOADED_AT) < EX_CATALOG_TTL_S
        ):
            return len(_CATALOG_LIST)

    if use_disk:
        disk_cnt = _load_catalog_from_disk(cache_path, source_tag)
        if disk_cnt is not None and disk_cnt > 0:
            return disk_cnt

    factory = client_factory or _default_mac_ex_client

    def _sync_warm() -> int:
        with _CATALOG_WARM_LOCK:
            with _CATALOG_LOCK:
                if (
                    _CATALOG_LIST
                    and _CATALOG_SOURCE == source_tag
                    and (time.monotonic() - _CATALOG_LOADED_AT) < EX_CATALOG_TTL_S
                ):
                    return len(_CATALOG_LIST)
            if use_disk:
                disk_cnt2 = _load_catalog_from_disk(cache_path, source_tag)
                if disk_cnt2 is not None and disk_cnt2 > 0:
                    return disk_cnt2
            fetched = _fetch_catalog_from_client(factory, DEFAULT_EX_CATALOG_TIMEOUT_S)
            if not fetched:
                with _CATALOG_LOCK:
                    return len(_CATALOG_LIST)
            rows, extra_als = fetched
            merged_cnt = _install_catalog(rows, extra_als, source_tag)
            if use_disk:
                with _CATALOG_LOCK:
                    snapshot_rows = list(_CATALOG_LIST)
                if snapshot_rows:
                    _save_catalog_to_disk(cache_path, snapshot_rows)
            return merged_cnt

    if blocking:
        return _sync_warm()

    if client_factory is None and os.environ.get("PYTEST_CURRENT_TEST"):
        with _CATALOG_LOCK:
            return len(_CATALOG_LIST)

    with _CATALOG_LOCK:
        cur_len = len(_CATALOG_LIST)
        if _CATALOG_BG_INFLIGHT:
            return cur_len
        _CATALOG_BG_INFLIGHT = True

    def _bg_runner() -> None:
        global _CATALOG_BG_INFLIGHT
        try:
            _sync_warm()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Global ex catalog background warmup failed: %s", exc)
        finally:
            with _CATALOG_LOCK:
                _CATALOG_BG_INFLIGHT = False

    threading.Thread(
        target=_bg_runner,
        name="panel-v2-global-ex-catalog-warm",
        daemon=True,
    ).start()
    return cur_len


def _score_search_row(
    row: List[Any],
    full_q: str,
    tokens: Sequence[str],
    extra_aliases_map: Dict[str, Tuple[str, ...]],
    query_wants_deriv: bool,
) -> Tuple[Tuple[Any, ...], bool]:
    code = str(row[0])
    name = str(row[1])
    market = int(row[2])
    ex_code = str(row[3])

    code_low = code.lower()
    ex_low = ex_code.lower()
    ex_comp = ex_low.replace(".", "").replace("-", "")
    name_low = name.lower()

    aliases = extra_aliases_map.get(code) or _SEED_ALIASES.get(code, ())
    alias_set = (
        frozenset(aliases)
        if code in extra_aliases_map
        else _SEED_ALIAS_SETS.get(code, _EMPTY_FROZENSET)
    )

    hk4 = ex_low[1:] if (market in HK_STOCK_MARKETS and len(ex_low) == 5 and ex_low.startswith("0")) else ""
    hk_strip = (ex_low.lstrip("0") or "0") if market in HK_STOCK_MARKETS else ""

    exact = False
    if (
        full_q == code_low
        or full_q == ex_low
        or (market == US_STOCK_MARKET and full_q == f"us:{ex_low}")
        or (hk4 and full_q in (hk4, f"{hk4}.hk", f"hk:{ex_low}", f"hk:{hk4}"))
    ):
        rank_tier = 0
        exact = True
    elif (
        full_q == name_low
        or (ex_comp != ex_low and full_q in (ex_comp, f"{ex_comp}.us"))
        or (hk_strip and full_q in (hk_strip, f"{hk_strip}.hk"))
    ):
        rank_tier = 1
        exact = True
    elif full_q in alias_set:
        rank_tier = 2
        exact = True
    elif len(tokens) > 1 and all(
        t in (code_low, ex_low, name_low, hk4, hk_strip) or t in alias_set
        for t in tokens
    ):
        rank_tier = 2
        exact = True
    elif ex_low.startswith(full_q) or code_low.startswith(full_q) or (hk4 and hk4.startswith(full_q)):
        rank_tier = 3
    elif name_low.startswith(full_q):
        rank_tier = 4
    elif any(a.startswith(full_q) for a in aliases):
        rank_tier = 5
    elif full_q in ex_low or full_q in code_low:
        rank_tier = 6
    elif full_q in name_low:
        rank_tier = 7
    else:
        rank_tier = 8

    if rank_tier <= 2 or query_wants_deriv:
        deriv_penalty = 0
    elif any(kw in name_low for kw in _DERIV_KEYWORDS):
        deriv_penalty = 1
    else:
        deriv_penalty = 0

    seed_idx = _SEED_ORDER.get(code)
    is_seed_rank = 0 if seed_idx is not None else 1
    seed_tie = seed_idx if seed_idx is not None else 999999

    sort_key = (
        rank_tier,
        deriv_penalty,
        is_seed_rank,
        len(ex_code),
        len(name),
        seed_tie,
        code,
    )
    return sort_key, exact


def search_global_symbols(
    q: str,
    *,
    limit: int = 12,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> List[Dict[str, Any]]:
    """双层零等待全域外盘检索（美股 / 美股ETF / 港股 / 外盘与港股指数）。

    - Tier 0：120+ 内置热门龙头与中英文/拼音首字母别名，0ms 瞬时命中；
    - Tier 1：~17,000 全量扩展市场标的（磁盘缓存 `<20ms` 载入；冷启动后台单飞异步热身不阻塞）；
    - 返回 `[{"code", "name", "kind", "market", "ex_code", "exact"}, ...]`。
    """
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        return []
    if lim <= 0:
        return []

    q_norm = _clean_name(unquote(str(q or ""))).lower()
    if not q_norm:
        return []
    tokens = [tok for tok in q_norm.split() if tok]
    if not tokens:
        return []
    full_q = " ".join(tokens)

    # 显式传入 client_factory 时同步加载该注入源以便单测确定性断言；实盘默认非阻塞热身
    warm_global_catalog(blocking=(client_factory is not None), client_factory=client_factory)

    with _CATALOG_LOCK:
        active_items: Sequence[List[Any]] = list(_CATALOG_LIST) if _CATALOG_LIST else _SEED_LIST
        extra_aliases_map = dict(_CATALOG_EXTRA_ALIASES)

    anchor = max(tokens, key=len)
    candidates = [row for row in active_items if anchor in row[4]]
    if len(tokens) > 1 and candidates:
        rest = [t for t in tokens if t != anchor]
        if rest:
            candidates = [row for row in candidates if all(t in row[4] for t in rest)]
    if not candidates:
        return []

    query_wants_deriv = any(h in full_q for h in _DERIV_QUERY_HINTS)
    scored: List[Tuple[Tuple[Any, ...], bool, List[Any]]] = []
    for row in candidates:
        skey, is_exact = _score_search_row(
            row,
            full_q,
            tokens,
            extra_aliases_map,
            query_wants_deriv,
        )
        scored.append((skey, is_exact, row))

    scored.sort(key=lambda item: item[0])
    out: List[Dict[str, Any]] = []
    for _skey, is_exact, row in scored[:lim]:
        mkt = int(row[2])
        out.append({
            "code": str(row[0]),
            "name": str(row[1]),
            "kind": _kind_for_market(mkt),
            "market": mkt,
            "ex_code": str(row[3]),
            "exact": bool(is_exact),
        })
    return out
