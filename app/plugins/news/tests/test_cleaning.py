# -*- coding: utf-8 -*-
"""Unit tests for Layer 1 cross-source cleaning and semantic deduplication (cleaning.py)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

_MOD_PATH = Path(__file__).resolve().parents[1] / "cleaning.py"
_SPEC = importlib.util.spec_from_file_location("news_cleaning", _MOD_PATH)
assert _SPEC and _SPEC.loader
cleaning = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cleaning)


def _row(
    uid: str,
    source: str,
    ts: int,
    title: str,
    content: str,
    codes: list[str] | None = None,
    group_id: int | None = None,
) -> dict:
    r = {
        "uid": uid,
        "source": source,
        "source_ts": ts,
        "title": title,
        "content": content,
        "title_show": cleaning.clean_title_show(title, content),
        "codes": list(codes or []),
        "_codes_all": list(codes or []),
        "names": list(codes or []),
        "_names_all": list(codes or []),
        "source_level": "C" if source == "cls" else "",
        "usability": "U2",
        "url": f"https://example.test/{uid}",
    }
    if group_id is not None:
        r["group_id"] = group_id
    return r


def test_digest_media_prefix_dedup_and_full_content_preserved():
    ts = 1798085452
    full_body = (
        "【财联社12月24日午间新闻精选】\n"
        "1、截至午间收盘，沪指跌0.1%，深证成指涨0.21%，创业板指涨0.1%。\n"
        "2、截至午间收盘，香港恒生指数涨0.36%；恒生科技指数涨0.71%。\n"
        "3、据财联社盯盘数据显示，两只科创50ETF盘中显著放量，截至发稿，最近10分钟科创50ETF易方达（588080）成交超17亿，科创50ETF华夏（588000）成交超10亿。\n"
        "4、今年育儿补贴已发放超过2900万人，明年1月4日开启新一年度申请。\n"
        "5、国家能源局发布1-11月份全国电力统计数据。"
    )
    trunc_body = (
        "【12月24日午间新闻精选】1、截至午间收盘，沪指跌0.1%，深证成指涨0.21%，创业板指涨0.1%。"
        "2、截至午间收盘，香港恒生指数涨0.36%；恒生科技指数涨0.71%。"
    )
    rows = [
        _row("cls:2571374", "cls", ts, "财联社12月24日午间新闻精选", full_body),
        _row("em:3963224895", "em", ts, "12月24日午间新闻精选", trunc_body, codes=["588000"]),
    ]
    clusters = cleaning.cluster_rows(rows)
    assert len(clusters) == 1
    merged = cleaning.merge_cluster(clusters[0])
    assert merged["group_n"] == 2
    assert merged["group_sources"] == 2
    assert merged["merged_count"] == 1
    assert merged["sources_list"] == ["cls", "em"]
    assert "今年育儿补贴已发放超过2900万人" in merged["content"]


def test_truncated_earlier_copy_keeps_earliest_uid_and_backfills_content():
    ts = 1798085452
    full_body = (
        "【财联社12月24日午间新闻精选】\n"
        "1、截至午间收盘，沪指跌0.1%，深证成指涨0.21%，创业板指涨0.1%。\n"
        "2、截至午间收盘，香港恒生指数涨0.36%；恒生科技指数涨0.71%。\n"
        "3、据财联社盯盘数据显示，两只科创50ETF盘中显著放量。\n"
        "4、今年育儿补贴已发放超过2900万人，明年1月4日开启新一年度申请。\n"
        "5、国家能源局发布1-11月份全国电力统计数据。"
    )
    trunc_body = (
        "【12月24日午间新闻精选】1、截至午间收盘，沪指跌0.1%，深证成指涨0.21%，创业板指涨0.1%。"
        "2、截至午间收盘，香港恒生指数涨0.36%；恒生科技指数涨0.71%。"
    )
    rows = [
        _row("em:early", "em", ts - 5, "12月24日午间新闻精选", trunc_body),
        _row("cls:full", "cls", ts, "财联社12月24日午间新闻精选", full_body),
    ]
    clusters = cleaning.cluster_rows(rows)
    assert len(clusters) == 1
    merged = cleaning.merge_cluster(clusters[0])
    assert merged["uid"] == "em:early"
    assert "今年育儿补贴已发放超过2900万人" in merged["content"]


def test_cross_source_body_dedup_and_aliases():
    ts = 1798067273
    pairs = [
        (
            _row("cls:c1", "cls", ts, "", "财联社12月24日电，中创新航在港交所公告，本公司与认购人订立认购协议，据此，认购人已有条件同意认购，而本公司已有条件同意配发及发行合共73,845,900股认购股份，认购价为每股认购股份10.55港元。"),
            _row("em:c1", "em", ts, "中创新航：与认购人订立认购协议 认购价为10.55港元", "中创新航在港交所公告，本公司与认购人订立认购协议，据此，认购人已有条件同意认购，而本公司已有条件同意配发及发行合共73,845,900股认购股份，认购价为每股认购股份10.55港元。"),
        ),
        (
            _row("cls:k1", "cls", ts, "", "财联社12月24日电，韩国KOSPI指数开盘上涨1.34%报5293.32点；日经225指数高开0.82%报60687.25点。"),
            _row("em:k1", "em", ts + 22, "日韩股市集体高开", "【日韩股市集体高开】韩国KOSPI指数开盘上涨1.34%，日经225指数高开0.82%。"),
        ),
        (
            _row(
                "cls:a1", "cls", ts,
                "艾森股份：科创半导体ETF华夏持股比例增至6.97%",
                "【艾森股份：科创半导体ETF华夏持股比例增至6.97%】财联社12月23日电，艾森股份(688720.SH)公告称，公司收到华夏基金管理有限公司代表华夏上证科创板半导体材料设备主题交易型开放式指数证券投资基金出具的股份权益变动情况告知函，持股比例由6.03%增至6.97%。",
                codes=["688720"],
            ),
            _row(
                "em:a1", "em", ts,
                "艾森股份：持股5%以上股东权益变动触及1%刻度",
                "【艾森股份：持股5%以上股东权益变动触及1%刻度】艾森股份(688720.SH)公告称，公司收到华夏基金管理有限公司代表华夏上证科创板半导体材料设备主题交易型开放式指数证券投资基金出具的股份权益变动情况告知函，持股比例由6.03%增至6.97%，触及1%刻度。",
                codes=["688720"],
            ),
        ),
        (
            _row("em:g1", "em", ts, "上海黄金交易所：拟于明年1月1日起下调白银延期合约延期补偿费率", "上海黄金交易所发布通知，拟于明年1月1日起下调白银延期合约延期补偿费率。"),
            _row("cls:g1", "cls", ts + 7, "上金所：2027年1月1日起下调白银延期合约延期补偿费率", "上金所发布通知，2027年1月1日起下调白银延期合约延期补偿费率。"),
        ),
        (
            _row("cls:w1", "cls", ts, "中央气象台发布寒潮蓝色预警：局地降温可达14℃以上", "中央气象台发布寒潮蓝色预警，受强冷空气影响预计新疆和中东部大部气温下降。"),
            _row("em:w1", "em", ts + 2243, "中央气象台12月23日06时发布寒潮蓝色预警", "中央气象台发布寒潮蓝色预警，受强冷空气影响预计新疆和中东部大部气温下降。"),
        ),
        (
            _row("cls:s1", "cls", ts, "美“星舰”首次在同一任务中实现助推器及飞船回收", "美国太空探索技术公司星舰飞船22日返回位于得克萨斯州的发射基地被发射塔机械臂捕获回收，完成第16次试飞任务，这是该公司首次在同一次试飞任务中实现飞船和助推器均返回发射场并被发射塔机械臂捕获。"),
            _row("em:s1", "em", ts, "美“星舰”首次在同一次任务中实现两级完整回收", "美国太空探索技术公司星舰飞船22日返回位于得克萨斯州的发射基地被发射塔机械臂捕获回收，完成第16次试飞任务，这是该公司首次在同一次试飞任务中实现飞船和助推器均返回发射场并被发射塔机械臂捕获。"),
        ),
    ]
    for r1, r2 in pairs:
        clusters = cleaning.cluster_rows([r1, r2])
        assert len(clusters) == 1, f"Expected merge: {r1['uid']} vs {r2['uid']}"


def test_guardrails_prevent_false_positive_merges():
    ts = 1798085452
    pairs = [
        # 1. Digest vs standalone flash
        (
            _row("em:d1", "em", ts, "12月24日午间新闻精选", "【12月24日午间新闻精选】1、截至午间收盘，沪指跌0.1%。2、截至午间收盘，香港恒生指数涨0.36%；恒生科技指数涨0.71%。"),
            _row("cls:f1", "cls", ts - 600, "", "财联社12月24日电，截至午间收盘，香港恒生指数涨0.36%，报22674.88点；恒生科技指数涨0.71%，报3618.08点。"),
        ),
        # 2. Index percentage milestone progression (1% vs 2%)
        (
            _row("cls:p1", "cls", ts, "", "财联社12月23日电，韩国KOSPI指数涨幅扩大至1%。三星电子涨超2%，SK海力士涨超1%。"),
            _row("cls:p2", "cls", ts + 192, "", "财联社12月23日电，韩国KOSPI指数涨幅扩大至2%，现报5277.58点。"),
        ),
        # 3. Same-source different trade-remedy products
        (
            _row("cls:t1", "cls", ts, "印度继续对涉华铝箔征收反倾销税", "据中国贸易救济信息网，印度财政部税收局发布通报称，接受印度商工部对原产于或进口自中国的铝箔作出的反倾销终裁建议，决定继续征收为期5年的反倾销税。"),
            _row("cls:t2", "cls", ts + 223, "印度对原产于或进口自中国的铜缆征收反倾销税", "据中国贸易救济信息网，印度财政部税收局发布通报称，接受印度商工部对原产于或进口自中国的铜缆作出的反倾销终裁建议，决定征收为期5年的反倾销税。"),
        ),
        # 4. Different H-share HKEX shareholding disclosures
        (
            _row("cls:h1", "cls", ts, "香港交易所信息显示，贝莱德在小米集团-WH股的持股比例于12月18日从4.94%升至5.02%。", "香港交易所信息显示，贝莱德在小米集团-WH股的持股比例于12月18日从4.94%升至5.02%。"),
            _row("em:h2", "em", ts + 26, "贝莱德在宁德时代H股的持股比例于12月18日从5.95%升至6.09%", "香港交易所信息显示，贝莱德在宁德时代H股的持股比例于12月18日从5.95%升至6.09%。", codes=["300750"]),
        ),
        # 5. Different companies with similar ETF shareholding boilerplate
        (
            _row("cls:e1", "cls", ts, "安集科技：科创半导体ETF华夏持股比例增至7.97%", "安集科技公告，公司收到华夏基金管理有限公司代表华夏上证科创板半导体材料设备主题交易型开放式指数证券投资基金出具的股份权益变动情况告知函。", codes=["688019"]),
            _row("cls:e2", "cls", ts + 1704, "艾森股份：科创半导体ETF华夏持股比例增至6.97%", "艾森股份公告，公司收到华夏基金管理有限公司代表华夏上证科创板半导体材料设备主题交易型开放式指数证券投资基金出具的股份权益变动情况告知函。", codes=["688720"]),
        ),
        # 6. Independent digests with different content
        (
            _row("em:dg1", "em", ts, "午间涨跌停股分析：55只涨停股、18只跌停股", "午间A股半日下来共有55只涨停股、18只跌停股，人形机器人概念爆发，斯菱智驱20CM涨停。", codes=["301550"]),
            _row("cls:dg2", "cls", ts + 1024, "12月24日午间涨停分析", "今日午盘全市场共52股涨停，连板股总数8只，20股封板未遂，封板率为72%。", codes=["002101"]),
        ),
    ]
    for r1, r2 in pairs:
        clusters = cleaning.cluster_rows([r1, r2])
        assert len(clusters) == 2, f"Unexpected merge: {r1['uid']} vs {r2['uid']}"

    # 7. Same-source different fiscal indicators even when one seed cluster already contains both cls and em
    fiscal_rows = [
        _row("em:fisc1", "em", ts, "财政部：1-11月证券交易印花税2675亿元 同比增长44.2%", "1-11月，全国一般公共预算收入209592亿元，同比增长4.5%。其中，全国税收收入174121亿元，同比增长5.6%。", group_id=49723),
        _row("cls:fisc1", "cls", ts + 213, "前11个月证券交易印花税收入2675亿元 同比增长44.2%", "财政部发布2026年1-11月财政收支情况，1-11月，印花税收入4907亿元，同比增长21.3%。其中，证券交易印花税收入2675亿元，同比增长44.2%。", group_id=49723),
        _row("cls:fisc2", "cls", ts + 75, "财政部：1-11月全国一般公共预算收入20.96万亿元 同比增长4.5%", "财政部数据显示，1-11月，全国一般公共预算收入209592亿元，同比增长4.5%。其中，全国税收收入174121亿元，同比增长5.6%。", group_id=49727),
    ]
    assert len(cleaning.cluster_rows(fiscal_rows)) == 2


def test_p0_signed_numbers_and_polarity_words_prevent_opposite_merge():
    ts = 1798085452
    assert cleaning._nums("拟捐赠85-90万股") == {85.0, 90.0}
    assert cleaning._nums("同比-10%") == {-10.0}
    assert cleaning._nums("同比+10%") == {10.0}

    opposite_pairs = [
        (
            _row("cls:s1", "cls", ts, "某公司：2026年营收同比增长+10%", "某公司公告称，2026年营收同比增长+10%。"),
            _row("em:s1", "em", ts + 10, "某公司：2026年营收同比下降-10%", "某公司公告称，2026年营收同比下降-10%。"),
        ),
        (
            _row("cls:s2", "cls", ts, "某公司：2026年营收100亿元 同比+10%", "某公司2026年营收100亿元，同比+10%。", codes=["600001"]),
            _row("em:s2", "em", ts + 10, "某公司：2026年营收100亿元 同比-10%", "某公司2026年营收100亿元，同比-10%。", codes=["600001"]),
        ),
        (
            _row("cls:s3", "cls", ts, "某公司：2026年净利润同比增长10%", "某公司公告称，2026年净利润同比增长10%。"),
            _row("em:s3", "em", ts + 10, "某公司：2026年净利润同比下降10%", "某公司公告称，2026年净利润同比下降10%。"),
        ),
        (
            _row("cls:s4", "cls", ts, "某公司：2026年盈利5亿元", "某公司公告称，2026年盈利5亿元。"),
            _row("em:s4", "em", ts + 10, "某公司：2026年亏损5亿元", "某公司公告称，2026年亏损5亿元。"),
        ),
        (
            _row("cls:s5", "cls", ts, "某公司：2026年净利5亿元", "某公司公告称，2026年净利5亿元。"),
            _row("em:s5", "em", ts + 10, "某公司：2026年净亏5亿元", "某公司公告称，2026年净亏5亿元。"),
        ),
    ]
    for r1, r2 in opposite_pairs:
        assert len(cleaning.cluster_rows([r1, r2])) == 2, f"Opposite polarity merged: {r1['uid']} vs {r2['uid']}"


def test_p1_cross_company_subject_and_hk_codes():
    ts = 1798085452
    no_merge_pairs = [
        (
            _row("cls:m1", "cls", ts, "贵州茅台2026年营收同比增长10%", "贵州茅台2026年营收同比增长10%。"),
            _row("em:m1", "em", ts + 5, "五粮液2026年营收同比增长10%", "五粮液2026年营收同比增长10%。"),
        ),
        (
            _row("cls:m2", "cls", ts, "贵州茅台营收同比增长10%", "贵州茅台营收同比增长10%。"),
            _row("em:m2", "em", ts + 5, "五粮液营收同比增长10%", "五粮液营收同比增长10%。"),
        ),
        (
            _row("cls:m3", "cls", ts, "华泰证券：预计今年净利增长10%", "华泰证券预计今年净利增长10%。"),
            _row("em:m3", "em", ts + 5, "国泰证券：预计今年净利增长10%", "国泰证券预计今年净利增长10%。"),
        ),
        (
            _row("cls:hk1", "cls", ts, "腾讯控股(00700.HK)：回购股份耗资10亿港元", "腾讯控股(00700.HK)公告，今日回购股份耗资10亿港元。"),
            _row("em:hk2", "em", ts + 5, "阿里巴巴(09988.HK)：回购股份耗资10亿港元", "阿里巴巴(09988.HK)公告，今日回购股份耗资10亿港元。"),
        ),
        (
            _row("cls:hk3", "cls", ts, "小米集团2026年营收同比增长15%", "小米集团2026年营收同比增长15%。"),
            _row("em:hk4", "em", ts + 5, "美团2026年营收同比增长15%", "美团2026年营收同比增长15%。"),
        ),
    ]
    for r1, r2 in no_merge_pairs:
        assert len(cleaning.cluster_rows([r1, r2])) == 2, f"Cross-company false merge: {r1['uid']} vs {r2['uid']}"

    # Same 5-digit HK code across sources with rewritten title should merge
    hk_same = [
        _row("cls:tx1", "cls", ts, "腾讯控股(00700.HK)：今日回购股份耗资10亿港元", "腾讯控股(00700.HK)公告称，今日于联交所回购股份耗资10亿港元。"),
        _row("em:tx1", "em", ts + 10, "腾讯耗资10亿港元回购股份", "腾讯控股(00700.HK)公告称，今日于联交所回购股份耗资10亿港元。"),
    ]
    assert len(cleaning.cluster_rows(hk_same)) == 1


def test_p2_empty_inputs_backfill_bracket_truncation_tiebreak_and_large_batch():
    import time

    ts = 1798085452
    # Empty / degenerate inputs
    assert cleaning.cluster_rows([]) == []
    assert cleaning.clean_title_show("", "") == ""
    assert cleaning.canonical_text("") == ""
    assert cleaning._nums("") == set()
    empty_rows = [_row("cls:e0", "cls", ts, "", ""), _row("em:e0", "em", ts + 1, "", "")]
    assert len(cleaning.cluster_rows(empty_rows)) == 2

    # Empty content on earliest rep should backfill fuller content from duplicate member
    merged = cleaning.merge_cluster([
        _row("em:nocontent", "em", ts, "央行在香港发行600亿元央票", ""),
        _row("cls:hascontent", "cls", ts + 5, "央行在香港发行600亿元央票", "人民银行通过香港金融管理局债务工具中央结算系统发行了600亿元央票。"),
    ])
    assert merged["uid"] == "em:nocontent"
    assert "600亿元央票" in merged["content"] and len(merged["content"]) > 20

    # 【...】 bracket title truncation respects limit
    long_bracket = cleaning.clean_title_show("", "【" + "甲" * 100 + "】正文内容", limit=68)
    assert len(long_bracket) == 69 and long_bracket.endswith("…")

    # Deterministic tie-breaking: two equally-scoring earlier clusters (cid=0, cid=1) -> third joins cid=0
    tie_a = _row("cls:tie_a", "cls", ts, "国际金价突破新关口 现货黄金同步走强 甲方观点", "国际金价突破新关口，现货黄金同步走强。", codes=["600547"])
    tie_b = _row("cls:tie_b", "cls", ts + 5, "国际金价突破新关口 现货黄金同步走强 乙方观点", "国际金价突破新关口，现货黄金同步走强。", codes=["600489"])
    tie_c = _row("em:tie_c", "em", ts + 10, "国际金价突破新关口 现货黄金同步走强", "国际金价突破新关口，现货黄金同步走强。")
    # Verify tie_a and tie_b stay separate (different A-share codes) while tie_c matches both equally via S2_substr
    tie_clusters = cleaning.cluster_rows([tie_a, tie_b, tie_c])
    assert len(tie_clusters) == 2
    assert {m["uid"] for m in tie_clusters[0]} == {"cls:tie_a", "em:tie_c"}
    assert {m["uid"] for m in tie_clusters[1]} == {"cls:tie_b"}

    # Hot bigram bucket (> 45 occurrences) + large batch (~600 rows)
    batch = [
        _row(f"cls:hot_{i}", "cls", ts + i * 2, f"A股市场早盘震荡第{i}号简讯板块轮动", f"A股市场早盘震荡第{i}号简讯，板块轮动明显，资金关注科技与消费方向。")
        for i in range(60)
    ]
    batch.extend(
        _row(f"em:bg_{i}", "em", ts + 200 + i * 2, f"独立快讯主题编号{i}行业景气度观察", f"独立快讯主题编号{i}显示行业景气度保持平稳，企业订单稳步增长。")
        for i in range(538)
    )
    batch.append(_row("cls:dup_target", "cls", ts + 1300, "A股市场早盘强势反弹 科技板块领涨", "财联社12月24日电，A股市场早盘强势反弹，科技板块领涨，创业板指大涨。"))
    batch.append(_row("em:dup_target", "em", ts + 1305, "A股市场早盘强势反弹 科技板块领涨", "A股市场早盘强势反弹，科技板块领涨，创业板指大涨。"))

    t0 = time.perf_counter()
    clusters = cleaning.cluster_rows(batch)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert elapsed_ms < 2000, f"Large batch too slow: {elapsed_ms:.1f}ms"
    dup_cluster = [c for c in clusters if any(m["uid"] == "cls:dup_target" for m in c)]
    assert len(dup_cluster) == 1
    assert {m["uid"] for m in dup_cluster[0]} == {"cls:dup_target", "em:dup_target"}


def test_review_round3_polarity_codeless_months_and_loss_normalization():
    ts = 1798085452

    # High #1: forecast polarity words & no bare 净利 positive bias
    polarity_no_merge = [
        (
            _row("cls:r3p1", "cls", ts, "某公司：2026年净利预减10%", "某公司2026年净利预减10%。"),
            _row("em:r3p1", "em", ts + 5, "某公司：2026年净利预增10%", "某公司2026年净利预增10%。"),
        ),
        (
            _row("cls:r3p2", "cls", ts, "某公司：2026年首亏5亿元", "某公司2026年首亏5亿元。"),
            _row("em:r3p2", "em", ts + 5, "某公司：2026年预盈5亿元", "某公司2026年预盈5亿元。"),
        ),
        (
            _row("cls:r3p3", "cls", ts, "某公司：2026年增亏5亿元", "某公司2026年增亏5亿元。"),
            _row("em:r3p3", "em", ts + 5, "某公司：2026年减亏5亿元", "某公司2026年减亏5亿元。"),
        ),
        (
            _row("cls:r3p4", "cls", ts, "某公司：2026年净利略减10%", "某公司2026年净利略减10%。"),
            _row("em:r3p4", "em", ts + 5, "某公司：2026年净利略增10%", "某公司2026年净利略增10%。"),
        ),
    ]
    for r1, r2 in polarity_no_merge:
        assert len(cleaning.cluster_rows([r1, r2])) == 2, f"Polarity bypass merged: {r1['title']} vs {r2['title']}"

    # High #2: codeless cross-company actions (listed verbs + unlisted-verb prefix guard)
    codeless_no_merge = [
        (
            _row("cls:r3c1", "cls", ts, "康美药业收到政府补助1000万元", "康美药业收到政府补助1000万元。"),
            _row("em:r3c1", "em", ts + 5, "恒瑞医药收到政府补助1000万元", "恒瑞医药收到政府补助1000万元。"),
        ),
        (
            _row("cls:r3c2", "cls", ts, "康美药业获得国家专利授权证书", "康美药业获得国家专利授权证书。"),
            _row("em:r3c2", "em", ts + 5, "恒瑞医药获得国家专利授权证书", "恒瑞医药获得国家专利授权证书。"),
        ),
        (
            _row("cls:r3c3", "cls", ts, "康美药业签署战略合作协议书", "康美药业签署战略合作协议书。"),
            _row("em:r3c3", "em", ts + 5, "恒瑞医药签署战略合作协议书", "恒瑞医药签署战略合作协议书。"),
        ),
        (
            _row("cls:r3c4", "cls", ts, "康美药业中标5亿元重大采购项目", "康美药业中标5亿元重大采购项目。"),
            _row("em:r3c4", "em", ts + 5, "恒瑞医药中标5亿元重大采购项目", "恒瑞医药中标5亿元重大采购项目。"),
        ),
        (
            _row("cls:r3c5", "cls", ts, "康美药业拿到政府补助1000万元", "康美药业拿到政府补助1000万元。"),
            _row("em:r3c5", "em", ts + 5, "恒瑞医药拿到政府补助1000万元", "恒瑞医药拿到政府补助1000万元。"),
        ),
    ]
    for r1, r2 in codeless_no_merge:
        assert len(cleaning.cluster_rows([r1, r2])) == 2, f"Codeless cross-company merged: {r1['title']} vs {r2['title']}"

    # Medium #1: month ranges & ASCII-hyphenated IDs do not pollute numeric guardrail
    assert cleaning._nums("1-11月证券交易印花税2675亿元 同比增长44.2%") == {2675.0, 44.2}
    assert cleaning._nums("苏州：1—11月全市完成固定资产投资4943.7亿元") == {4943.7}
    assert cleaning._nums("德琪医药触发2000万美元ATG-201里程碑付款") == {2000.0, 201.0}
    month_diff = [
        _row("cls:r3m1", "cls", ts, "苏州：1-11月全市固定资产投资4943亿元", "苏州1-11月全市固定资产投资4943亿元。"),
        _row("em:r3m1", "em", ts + 5, "苏州：1-11月全市固定资产投资8351亿元", "苏州1-11月全市固定资产投资8351亿元。"),
    ]
    assert len(cleaning.cluster_rows(month_diff)) == 2

    # Medium #2: negative earnings unified with unsigned loss wording
    assert cleaning._nums("某公司：2026年净利润 -10 亿元") == {-10.0}
    assert cleaning._nums("某公司：2026年净利润亏损 10 亿元") == {-10.0}
    assert cleaning._nums("预计净利润亏损8亿元至10亿元") == {-8.0, -10.0}
    loss_equiv = [
        _row("cls:r3l1", "cls", ts, "某公司：2026年净利润 -10 亿元", "某公司公告，2026年净利润 -10 亿元。"),
        _row("em:r3l1", "em", ts + 5, "某公司：2026年净利润亏损 10 亿元", "某公司公告，2026年净利润亏损 10 亿元。"),
    ]
    assert len(cleaning.cluster_rows(loss_equiv)) == 1
    loss_range_equiv = [
        _row("cls:r3l2", "cls", ts, "某公司：预计2026年净利润-10亿元至-8亿元", "某公司预计2026年净利润-10亿元至-8亿元。"),
        _row("em:r3l2", "em", ts + 5, "某公司：预计2026年净利润亏损8亿元至10亿元", "某公司预计2026年净利润亏损8亿元至10亿元。"),
    ]
    assert len(cleaning.cluster_rows(loss_range_equiv)) == 1
    neg_vs_pos = [
        _row("cls:r3l3", "cls", ts, "某公司：2026年净利润-10亿元", "某公司2026年净利润-10亿元。"),
        _row("em:r3l3", "em", ts + 5, "某公司：2026年净利润+10亿元", "某公司2026年净利润+10亿元。"),
    ]
    assert len(cleaning.cluster_rows(neg_vs_pos)) == 2

