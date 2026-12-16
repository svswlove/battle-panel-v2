# -*- coding: utf-8 -*-
"""外盘扩展行情规格表、Tier 0 热门美股/港股/指数种子与纯代码解析（quotes_tdx）。"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import unquote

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
    "^IXIC": _spec("^IXIC", DEFAULT_INTL_MARKET, "A_IXIC", "纳斯达克"),
    "^GSPC": _spec("^GSPC", DEFAULT_INTL_MARKET, "A_SPX", "标普500"),
    "^DJI": _spec("^DJI", DEFAULT_INTL_MARKET, "A_DJI", "道琼斯"),
    "^N225": _spec("^N225", DEFAULT_INTL_MARKET, "NK0Y", "日经225", fallbacks=("C_NQJP",)),
    "^KS11": _spec("^KS11", DEFAULT_INTL_MARKET, "D_NQKR", "韩国KOSPI"),
    "NQ=F": _spec("NQ=F", DEFAULT_INTL_MARKET, "A_NDX", "纳指期货"),
    "^HSI": _spec("^HSI", HK_INDEX_MARKET, "HSI", "恒生指数"),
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

_GLOBAL_SEED_RAW: Tuple[Tuple[str, str, str, int, str, Tuple[str, ...]], ...] = (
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


def resolve_global_index_base(
    code: str,
    *,
    name_lookup: Any = None,
    catalog_index_lookup: Any = None,
) -> Optional[Dict[str, Any]]:
    """纯函数：将外盘指数/期货、美股（`.US`/`US:`）、港股（`.HK`）代码归一为标准规格字典。"""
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

    def _get_name(canonical: str, fallback: str) -> str:
        if callable(name_lookup):
            hit = name_lookup(canonical)
            if hit:
                return str(hit)
        seed = _SEED_BY_CODE.get(canonical)
        if seed is not None and seed[1]:
            return str(seed[1])
        return fallback

    us_ticker = _parse_us_ticker(decoded)
    if us_ticker is not None:
        canonical = f"{us_ticker}.US"
        return {
            "code": canonical,
            "market": US_STOCK_MARKET,
            "ex_code": us_ticker,
            "fallbacks": (),
            "name": _get_name(canonical, us_ticker),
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
            "name": _get_name(canonical, hk_digits),
            "decimals": 3,
            "kind": "港股",
            "is_stock": True,
        }

    if callable(catalog_index_lookup):
        idx_spec = catalog_index_lookup(decoded)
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
