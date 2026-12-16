# -*- coding: utf-8 -*-
"""外盘扩展行情规格表、Tier 0 热门美股/港股/指数种子与纯代码解析（quotes_tdx）。"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import unquote

DEFAULT_INTL_MARKET, HK_INDEX_MARKET, HK_MAIN_MARKET, HK_GEM_MARKET, US_STOCK_MARKET = 12, 27, 31, 48, 74
HK_STOCK_MARKETS: Tuple[int, int] = (HK_MAIN_MARKET, HK_GEM_MARKET)
CATALOG_MARKETS: Tuple[int, ...] = (US_STOCK_MARKET, HK_MAIN_MARKET, HK_GEM_MARKET, DEFAULT_INTL_MARKET, HK_INDEX_MARKET)
DEFAULT_INTL_CODES: tuple[str, ...] = ("A_DJI", "A_SPX", "A_IXIC", "NK0Y", "C_NQJP", "D_NQKR")

_US_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,9}$")
_HK_DIGITS_RE = re.compile(r"^\d{4,5}$")


def _spec(
    code: str, market: int, ex_code: str, name: str, *,
    fallbacks: Tuple[str, ...] = (), decimals: int = 2, kind: str = "外盘", is_stock: bool = False,
) -> Dict[str, Any]:
    return {
        "code": code, "market": int(market), "ex_code": ex_code, "fallbacks": tuple(fallbacks),
        "name": name, "decimals": int(decimals), "kind": kind, "is_stock": bool(is_stock),
    }


_INDEX_ROWS = (
    ("^IXIC", 12, "A_IXIC", "纳斯达克", ()), ("^GSPC", 12, "A_SPX", "标普500", ()),
    ("^DJI", 12, "A_DJI", "道琼斯", ()), ("^N225", 12, "NK0Y", "日经225", ("C_NQJP",)),
    ("^KS11", 12, "D_NQKR", "韩国KOSPI", ()), ("NQ=F", 12, "A_NDX", "纳指期货", ()),
    ("^HSI", 27, "HSI", "恒生指数", ()), ("A_IXIC", 12, "A_IXIC", "纳斯达克", ()),
    ("A_SPX", 12, "A_SPX", "标普500", ()), ("A_DJI", 12, "A_DJI", "道琼斯", ()),
    ("A_NDX", 12, "A_NDX", "纳斯达克100", ()), ("NK0Y", 12, "NK0Y", "日经225期指", ("C_NQJP",)),
    ("C_NQJP", 12, "C_NQJP", "纳斯达克日本", ()), ("D_NQKR", 12, "D_NQKR", "纳斯达克韩国", ()),
    ("A_SOX", 12, "A_SOX", "费城半导体", ()), ("A_HXC", 12, "A_HXC", "金龙中国指数", ()),
    ("CNY0", 12, "CNY0", "富时A50期指", ()), ("HSI", 27, "HSI", "恒生指数", ()),
    ("HZ5017", 27, "HZ5017", "恒生科技指数", ()), ("B_DAX", 12, "B_DAX", "德国DAX", ()),
)
GLOBAL_INDEX_SPECS: Dict[str, Dict[str, Any]] = {
    cd: _spec(cd, mkt, ex, nm, fallbacks=fb) for cd, mkt, ex, nm, fb in _INDEX_ROWS
}
_EX_PAIR_TO_CANONICAL: Dict[Tuple[int, str], str] = {
    (12, "A_IXIC"): "^IXIC", (12, "A_SPX"): "^GSPC", (12, "A_DJI"): "^DJI",
    (12, "NK0Y"): "^N225", (12, "C_NQJP"): "^N225", (12, "D_NQKR"): "^KS11",
    (12, "A_NDX"): "NQ=F", (12, "A_SOX"): "A_SOX", (12, "A_HXC"): "A_HXC",
    (12, "CNY0"): "CNY0", (12, "B_DAX"): "B_DAX", (27, "HSI"): "HSI", (27, "HZ5017"): "HZ5017",
}

# Tier 0 种子表："代码|名称|别名1,别名2,..."，分号分隔多项，市场与 ex_code 自动推导
_SEED_TABLE = """
NVDA.US|英伟达|nvidia,ywd,geforce,cuda ; AMD.US|超威半导体|amd,advanced micro devices,cwbdt,cw,苏妈
AAPL.US|苹果|apple,pg,iphone ; TSLA.US|特斯拉|tesla,tsl
MSFT.US|微软|microsoft,wr ; GOOGL.US|谷歌A|谷歌,google,alphabet,gg,gga
GOOG.US|谷歌C|谷歌,google,alphabet,gg,ggc ; AMZN.US|亚马逊|amazon,ymx
META.US|Meta|脸书,facebook,fb,ls ; TSM.US|台积电|tsmc,taiwan semiconductor,tjd
AVGO.US|博通|broadcom,bt ; ASML.US|阿斯麦|asml,asm,光刻机
ARM.US|Arm|arm holdings,安谋 ; INTC.US|英特尔|intel,yte
MU.US|美光科技|美光,micron,mg,mgkj ; QCOM.US|高通|qualcomm,gt
SMCI.US|超微电脑|super micro,supermicro,cwdn ; ORCL.US|甲骨文|oracle,jgw
CRM.US|赛富时|salesforce,sfs ; PLTR.US|Palantir|帕兰提尔,pltr
NFLX.US|奈飞|netflix,nf,网飞 ; UBER.US|优步|uber,yb
COIN.US|Coinbase|coinbase,coinbase global ; MSTR.US|Strategy|微策,微策略,microstrategy,wc,wcl
LLY.US|礼来|eli lilly,lilly,ll ; NVO.US|诺和诺德|novo nordisk,nhnd
JPM.US|摩根大通|jpmorgan,jp morgan,mgdt ; GS.US|高盛|goldman sachs,goldman,gs
BRK.B.US|伯克希尔B|伯克希尔,伯克希尔哈撒韦,伯克希尔哈撒韦 b,berkshire,brkb,bkxe,bkxeb,巴菲特 ; BRK.A.US|伯克希尔A|伯克希尔哈撒韦 a,berkshire a,brka,bkxea
WMT.US|沃尔玛|walmart,wem ; COST.US|开市客|好市多,costco,ksk,hsd
DIS.US|迪士尼|disney,dsn ; NKE.US|耐克|nike,nk
BA.US|波音|boeing,by ; KO.US|可口可乐|coca cola,cocacola,kkkl
PEP.US|百事可乐|pepsi,pepsico,bskl ; MCD.US|麦当劳|mcdonalds,mdl
SBUX.US|星巴克|starbucks,xbk ; V.US|Visa|维萨,visa
MA.US|万事达|mastercard,wsd ; BAC.US|美国银行|bank of america,mgyh
MS.US|摩根士丹利|morgan stanley,mgsdl,大摩 ; C.US|花旗集团|花旗,citigroup,citi,hqjt
UNH.US|联合健康|unitedhealth,lhjk ; JNJ.US|强生|johnson,qs
PFE.US|辉瑞|pfizer,hr ; MRK.US|默沙东|merck,msd
ABBV.US|艾伯维|abbvie,abw ; XOM.US|埃克森美孚|exxon,exxonmobil,aksmf
CVX.US|雪佛龙|chevron,xfl ; PG.US|宝洁|procter gamble,bj
HD.US|家得宝|home depot,jdb ; CAT.US|卡特彼勒|caterpillar,ktbl
GE.US|通用电气|general electric,tydq ; IBM.US|IBM|国际商业机器,ibm
CSCO.US|思科|cisco,sk ; ADBE.US|Adobe|奥多比,adobe
NOW.US|ServiceNow|servicenow ; PANW.US|派拓网络|palo alto,ptwl
CRWD.US|CrowdStrike|crowdstrike,众击 ; SNOW.US|Snowflake|snowflake,雪花
SHOP.US|Shopify|shopify ; SPOT.US|Spotify|spotify,声田
APP.US|AppLovin|applovin ; DELL.US|戴尔科技|戴尔,dell,dekj
ANET.US|Arista网络|arista,anet ; MRVL.US|迈威尔科技|美满电子,marvell,mwekj,mmdz
LRCX.US|泛林集团|lam research,fljt ; AMAT.US|应用材料|applied materials,yycl
KLAC.US|科磊|kla,kl ; TXN.US|德州仪器|texas instruments,dzyq
HOOD.US|Robinhood|robinhood,罗宾汉 ; BABA.US|阿里巴巴|阿里,alibaba,albb
PDD.US|拼多多|pinduoduo,temu,pdd ; JD.US|京东|jd.com,jd
BIDU.US|百度|baidu,bd ; NTES.US|网易|netease,wy
NIO.US|蔚来|nio,wl ; XPEV.US|小鹏汽车|小鹏集团,小鹏,xpeng,xpqc
LI.US|理想汽车|理想,li auto,lxqc ; BILI.US|哔哩哔哩|bilibili,b站,blbl
FUTU.US|富途控股|富途,futu,ftkg ; TIGR.US|老虎证券|tiger,up fintech,lhzq
TME.US|腾讯音乐|tencent music,txyy ; TCOM.US|携程网|携程,trip.com,xcw,xc
BEKE.US|贝壳|ke holdings,bk ; QQQ.US|纳指100ETF|invesco qqq,nasdaq100指数etf,nz100etf
SPY.US|标普500ETF|spdr s&p 500,标普500 etf-spdr,bp500etf ; DIA.US|道指ETF|spdr dow jones,dzetf
IWM.US|罗素2000ETF|russell 2000,ls2000etf ; SMH.US|半导体ETF|vaneck semiconductor,bdtetf
SOXX.US|费城半导体ETF|ishares semiconductor,fcbdtetf ; SOXL.US|3倍做多半导体|半导体三倍做多,direxion semiconductor bull 3x,3bzdbdt
SOXS.US|3倍做空半导体|半导体三倍做空,direxion semiconductor bear 3x,3bzkbdt ; TQQQ.US|3倍做多纳指|nasdaq1003倍做多,proshares ultrapro qqq,3bzdnz
SQQQ.US|3倍做空纳指|nasdaq1003倍做空,proshares ultrapro short qqq,3bzknz ; TLT.US|20年美债ETF|国债20+年债券,美债etf,ishares 20+ year treasury,20nmzetf
GLD.US|黄金ETF|金条价格etf,spdr gold,hjetf ; SLV.US|白银ETF|ishares silver,byetf
IBIT.US|比特币ETF|ishares bitcoin,bitcoin etf,btbetf ; FXI.US|中国大盘股ETF|ishares china large-cap,zgdpgetf
KWEB.US|中概互联网ETF|kraneshares csi china internet,zghlwetf ; YINN.US|3倍做多富时中国|direxion china bull 3x,3bzdfszg
YANG.US|3倍做空富时中国|direxion china bear 3x,3bzkfszg ; 00700.HK|腾讯控股|腾讯,tencent,tx,txkg,0700,700
09988.HK|阿里巴巴-W|阿里巴巴,阿里,alibaba,albb,9988 ; 03690.HK|美团-W|美团,meituan,mt,3690
01810.HK|小米集团-W|小米,小米集团,xiaomi,xm,xmjt,1810 ; 00981.HK|中芯国际|中芯,smic,zxgj,0981,981
01211.HK|比亚迪股份|比亚迪,byd,bydgf,1211 ; 09888.HK|百度集团-SW|百度,百度集团-w,baidu,bd,bdjt,9888
09618.HK|京东集团-SW|京东,京东集团,jd,jdjt,9618 ; 01024.HK|快手-W|快手,kuaishou,ks,1024
09999.HK|网易-S|网易,netease,wy,9999 ; 09992.HK|泡泡玛特|pop mart,popmart,ppmt,9992
02015.HK|理想汽车-W|理想汽车,理想,li auto,lxqc,2015 ; 09868.HK|小鹏汽车-W|小鹏汽车,小鹏集团-w,小鹏,xpeng,xpqc,9868
09866.HK|蔚来-SW|蔚来,nio,wl,9866 ; 09626.HK|哔哩哔哩-W|哔哩哔哩,bilibili,blbl,9626
00388.HK|香港交易所|港交所,hkex,xgjys,gjs,0388,388 ; 00941.HK|中国移动|china mobile,zgyd,0941,941
00883.HK|中国海洋石油|中海油,cnooc,zghysy,zhy,0883,883 ; 02318.HK|中国平安|平安,ping an,zgpa,2318
00005.HK|汇丰控股|汇丰,hsbc,hfkg ; 01299.HK|友邦保险|友邦,aia,ybbx,1299
01347.HK|华虹半导体|华虹,huahong,hhbdt,1347 ; 02899.HK|紫金矿业|zijin,zjky,2899
^IXIC|纳斯达克|纳指,纳斯达克综合,nasdaq,ixic,a_ixic,nsdk,nz ; ^GSPC|标普500|标普,标准普尔500,s&p 500,spx,gspc,a_spx,bp500
^DJI|道琼斯|道指,道琼斯工业,dow jones,dji,a_dji,dqs,dz ; ^N225|日经225|日经,日经225期指,nikkei,n225,nk0y,c_nqjp,rj225
^KS11|韩国KOSPI|韩国综指,纳斯达克韩国,kospi,ks11,d_nqkr,hgkospi ; NQ=F|纳指期货|纳斯达克100,纳指100,nasdaq 100,ndx,a_ndx,nq,nzqh
A_SOX|费城半导体|纳指费城半导体,phlx semiconductor,sox,fcbdt ; A_HXC|金龙中国指数|纳斯达克中国金龙,纳指金龙中国指数,中概金龙,golden dragon,hxc,jlzgzs
HSI|恒生指数|恒指,^hsi,hang seng,hszs,hz ; HZ5017|恒生科技指数|恒生科技,恒科,hstech,hskj,hskjzs
CNY0|富时A50期指|富时a50,富时a50期指连续,a50,ftse china a50,fsa50 ; B_DAX|德国DAX|德国dax指数,dax,dgdax
"""


def _clean_text(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).replace("\x00", "")
    return ("".join(ch for ch in s if ord(ch) >= 32) if any(ord(ch) < 32 for ch in s) else s).strip()


def _clean_name(val: Any) -> str:
    s = _clean_text(val)
    return unicodedata.normalize("NFKC", s).strip() if s else ""


def _kind_for_market(market: int) -> str:
    return "美股" if market == US_STOCK_MARKET else ("港股" if market in HK_STOCK_MARKETS else "外盘")


def _make_search_blob(code: str, name: str, market: int, ex_code: str, aliases: Sequence[str] = ()) -> str:
    cl, el, nl = code.lower(), ex_code.lower(), name.lower()
    parts: List[str] = [cl, nl, _kind_for_market(market)]
    if el not in cl:
        parts.append(el)
    if ("." in el or "-" in el) and (ex_comp := el.replace(".", "").replace("-", "")) != el:
        parts.append(ex_comp)
    if market == US_STOCK_MARKET:
        parts.append(f"us:{el}")
    elif market in HK_STOCK_MARKETS:
        parts.append(f"hk:{el}")
        if len(el) == 5 and el.startswith("0"):
            parts.append(f"hk:{el[1:]}")
    for al in aliases:
        if (al_c := _clean_name(al).lower()) and al_c not in cl and al_c != nl:
            parts.append(al_c)
    return "\t".join(parts)


_EMPTY_FROZENSET: frozenset[str] = frozenset()
_SEED_LIST: List[List[Any]] = []
_SEED_BY_CODE: Dict[str, List[Any]] = {}
_SEED_ORDER: Dict[str, int] = {}
_SEED_ALIASES: Dict[str, Tuple[str, ...]] = {}
_SEED_ALIAS_SETS: Dict[str, frozenset[str]] = {}

for _idx, _entry in enumerate(
    item.strip() for ln in _SEED_TABLE.splitlines() for item in ln.split(" ; ") if item.strip()
):
    _scd, _snm, _als_str = _entry.split("|", 2)
    if _scd.endswith(".US"):
        _smkt, _sex = US_STOCK_MARKET, _scd[:-3]
    elif _scd.endswith(".HK"):
        _smkt, _sex = HK_MAIN_MARKET, _scd[:-3]
    else:
        _sp = GLOBAL_INDEX_SPECS[_scd]
        _smkt, _sex = int(_sp["market"]), str(_sp["ex_code"])
    _norm_als = tuple(dict.fromkeys(_clean_name(a).lower() for a in _als_str.split(",") if _clean_name(a)))
    _row: List[Any] = [_scd, _snm, _smkt, _sex, _make_search_blob(_scd, _snm, _smkt, _sex, _norm_als)]
    _SEED_LIST.append(_row)
    _SEED_BY_CODE[_scd], _SEED_ORDER[_scd] = _row, _idx
    _SEED_ALIASES[_scd], _SEED_ALIAS_SETS[_scd] = _norm_als, frozenset(_norm_als)


def _parse_us_ticker(decoded: str) -> Optional[str]:
    cand = decoded[3:].strip() if decoded.startswith("US:") else (decoded[:-3].strip() if decoded.endswith(".US") else "")
    if not cand or cand[-1] in "._-" or ".." in cand or not _US_TICKER_RE.match(cand) or not any("A" <= ch <= "Z" for ch in cand):
        return None
    return cand


def _parse_hk_digits(decoded: str) -> Optional[str]:
    cand = decoded[3:].strip() if decoded.startswith("HK:") else (decoded[:-3].strip() if decoded.endswith(".HK") else "")
    if not _HK_DIGITS_RE.match(cand):
        return None
    digits5 = cand.zfill(5)
    return digits5 if int(digits5) > 0 else None


def resolve_global_index_base(
    code: str, *, name_lookup: Any = None, catalog_index_lookup: Any = None,
) -> Optional[Dict[str, Any]]:
    if code is None or not (decoded := unquote(str(code).strip()).strip().upper()):
        return None
    if (sp := GLOBAL_INDEX_SPECS.get(decoded)) is not None:
        return dict(sp, fallbacks=tuple(sp["fallbacks"]))

    def _get_name(canonical: str, fallback: str) -> str:
        if callable(name_lookup) and (hit := name_lookup(canonical)):
            return str(hit)
        seed = _SEED_BY_CODE.get(canonical)
        return str(seed[1]) if (seed is not None and seed[1]) else fallback

    if (us_ticker := _parse_us_ticker(decoded)) is not None:
        canonical = f"{us_ticker}.US"
        return _spec(canonical, US_STOCK_MARKET, us_ticker, _get_name(canonical, us_ticker), decimals=2, kind="美股", is_stock=True)
    if (hk_digits := _parse_hk_digits(decoded)) is not None:
        canonical = f"{hk_digits}.HK"
        mkt = HK_GEM_MARKET if hk_digits.startswith("08") else HK_MAIN_MARKET
        return _spec(canonical, mkt, hk_digits, _get_name(canonical, hk_digits), decimals=3, kind="港股", is_stock=True)
    if callable(catalog_index_lookup) and (idx_spec := catalog_index_lookup(decoded)) is not None:
        return _spec(idx_spec["code"], int(idx_spec["market"]), idx_spec["ex_code"], idx_spec["name"])
    return None
