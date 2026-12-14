# -*- coding: utf-8 -*-
"""review 纸面首屏英雄区、三问台账、消息面驱动与盯盘/自查卡片变换。"""
from __future__ import annotations

import html as _html_mod
import re

from app.shared.plugin_kit import load_sibling_module

_T = load_sibling_module(__file__, __package__ or "", "review", "paper_tables")
_plain_text = _T._plain_text


def _colorize_html_numbers(frag):
    """仅对 HTML 标签外的有符号涨跌/份额/金额上色，不破坏内部标签与已有着色。"""
    if not frag:
        return frag
    parts = re.split(r"(<[^>]+>)", frag)
    out, skip = [], 0
    num_re = re.compile(r"(?<![\d.,%％])([+＋]|[-−－–])(\d[\d,]*(?:\.\d+)?(?:\s*(?:[%％]|pp|亿份|亿))?)")
    for pt in parts:
        if pt.startswith("<"):
            if re.match(r"<span[^>]*\b(?:pct|rvp-up|rvp-dn)\b", pt):
                skip += 1
            elif pt.startswith("</span") and skip > 0:
                skip -= 1
            out.append(pt)
        elif skip == 0:
            out.append(num_re.sub(
                lambda m: ('<span class="%s">%s%s</span>' % (
                    "rvp-up" if m.group(1) in ("+", "\uff0b") else "rvp-dn",
                    m.group(1), m.group(2),
                )) if (m.group(2)[-1] in "%％p亿份" or "." in m.group(2)) else m.group(0),
                pt,
            ))
        else:
            out.append(pt)
    return "".join(out)


def _hang_card_html(line):
    m_id = re.match(r"^<strong>(H\d{6,8}-\d+)</strong>\s*[：:]?\s*([\s\S]*)$", line)
    if m_id:
        body = _colorize_html_numbers(m_id.group(2).strip())
        return '<div class="rvp-hang-card"><span class="rvp-hang-id">%s</span>%s</div>' % (
            _html_mod.escape(m_id.group(1)), body)
    return '<div class="rvp-hang-card">%s</div>' % _colorize_html_numbers(line)


def _parse_ledger_blocks(inner):
    """把引用块内的 <p> 与紧随 <ul>/<ol> 归一为 [(head_html, [item_html, ...])]。"""
    tokens = re.findall(r"<(p|ul|ol)\b[^>]*>([\s\S]*?)</\1>", inner)
    blocks = []
    i, n = 0, len(tokens)
    while i < n:
        tag, content = tokens[i]
        if tag == "p":
            if i + 1 < n and tokens[i + 1][0] in ("ul", "ol"):
                lis = [re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", x.strip())
                       for x in re.findall(r"<li>([\s\S]*?)</li>", tokens[i + 1][1])]
                blocks.append((content.strip(), lis))
                i += 2
                continue
            lines = [ln.strip() for ln in content.split("\n") if ln.strip()]
            blocks.append((content.strip(), lines))
        i += 1
    return blocks


def _transform_q3_ledger(html):
    q_re = re.compile(r'<div class="(?:quote|meta)">([\s\S]*?)</div>')

    def _repl(m):
        inner = m.group(1)
        if not any(k in inner for k in ("昨日核销", "今天真正学到的", "今日新挂")):
            return m.group(0)
        blocks = _parse_ledger_blocks(inner)
        if not blocks:
            return m.group(0)

        groups = []
        for raw_p, items in blocks:
            if not items:
                continue
            first_line = items[0] if raw_p != items[0] and len(items) > 1 and "\n" in raw_p else raw_p.split("\n")[0].strip()
            head_plain = _plain_text(first_line)
            is_list_items = "\n" not in raw_p and items != [raw_p]

            if head_plain.startswith("今日新挂"):
                m_h = re.match(r"^(<strong>[^<]+</strong>)\s*[：:]\s*([\s\S]+)$", raw_p.strip())
                if m_h:
                    parts = [x.strip() for x in re.split(r"[；;](?=\s*<strong>H\d)", m_h.group(2).strip()) if x.strip()]
                    if parts and any(re.match(r"^<strong>H\d{6,8}-\d+</strong>", pt) for pt in parts):
                        groups.append(
                            '<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div><div class="rvp-hang-grid">%s</div></div>'
                            % (_html_mod.escape(_plain_text(m_h.group(1))), "".join(_hang_card_html(pt) for pt in parts))
                        )
                        continue
                sub_items = items if is_list_items else items[1:]
                if sub_items:
                    cards = [_hang_card_html(re.sub(r"^[-*•]\s+", "", ln)) for ln in sub_items]
                    groups.append(
                        '<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div><div class="rvp-hang-grid">%s</div></div>'
                        % (_html_mod.escape(head_plain), "".join(cards))
                    )
                    continue

            if head_plain.startswith("昨日核销"):
                sub_items = items if is_list_items else items[1:]
                if sub_items:
                    m_sub = re.match(r"^昨日核销\s*[（(]([^）)]+)[）)]", head_plain)
                    hd_html = "昨日核销" + ((' <small>%s</small>' % _html_mod.escape(m_sub.group(1))) if m_sub else "")
                    cards = []
                    for ln in sub_items:
                        ln_c = re.sub(r"^[-*•]\s+", "", ln)
                        ml = re.match(r"^<strong>([\s\S]*?)</strong>\s*([\s\S]*)$", ln_c)
                        lead_raw, body_raw = (ml.group(1).strip(), ml.group(2).strip()) if ml else (ln_c, "")
                        cls = "is-hit" if "✅" in lead_raw else ("is-miss" if "❌" in lead_raw else "is-void")
                        pill = ('<span class="rvp-pill rvp-pill-green">命中</span>' if "✅" in lead_raw else
                                '<span class="rvp-pill rvp-pill-red">未命中</span>' if "❌" in lead_raw else
                                '<span class="rvp-pill rvp-pill-gray">作废</span>' if ("⚪" in lead_raw or "作废" in lead_raw) else "")
                        lead_show = re.sub(r"\s*→\s*(?:✅|❌|⚪)\s*", " · ", lead_raw).strip(" 。")
                        lead_show = re.sub(r"\s*·\s*(?:未命中|命中|作废)\s*$", "", lead_show)
                        lead_show = re.sub(r"\s*·\s*(?:未命中|命中|作废)[，,、\s]*", " · ", lead_show)
                        lead_show = re.sub(r"\s*·\s*[（(]([^）)]+)[）)]\s*$", r" · \1", lead_show)
                        cards.append('<div class="rvp-ver-card %s"><div class="rvp-ver-top">%s<span>%s</span></div>%s</div>'
                                     % (cls, pill, lead_show,
                                        ('<div class="rvp-ver-body">%s</div>' % _colorize_html_numbers(body_raw)) if body_raw else ""))
                    groups.append('<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div><div class="rvp-ver-list">%s</div></div>' % (hd_html, "".join(cards)))
                    continue

            if "学到的" in head_plain:
                sub_items = items if is_list_items else items[1:]
                if sub_items:
                    m_sub = re.search(r"[（(]([^）)]+)[）)]", head_plain)
                    hd_title = re.sub(r"[（(][^）)]+[）)]", "", head_plain).strip()
                    hd_html = _html_mod.escape(hd_title) + ((' <small>%s</small>' % _html_mod.escape(m_sub.group(1))) if m_sub else "")
                    cards = []
                    for idx, ln in enumerate(sub_items, 1):
                        ln_c = re.sub(r"^\d+\.\s+", "", ln)
                        ml = re.match(r"^<strong>((?:(?!</strong>).)*?)</strong>\s*([\s\S]*)$", ln_c)
                        t_html, b_html = (ml.group(1).strip(), ml.group(2).strip()) if ml else (ln_c, "")
                        cards.append('<div class="rvp-learn-card"><div class="rvp-learn-no">%02d</div><div><div class="rvp-learn-t">%s</div>%s</div></div>'
                                     % (idx, t_html, ('<div class="rvp-learn-b">%s</div>' % _colorize_html_numbers(b_html)) if b_html else ""))
                    groups.append('<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div><div class="rvp-learn-list">%s</div></div>' % (hd_html, "".join(cards)))
                    continue
                m_one = re.match(r"^\s*<strong>([^<]*学到的[^<]*)</strong>\s*[：:]\s*([\s\S]+)$", raw_p.strip())
                if m_one:
                    groups.append(
                        '<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div><div class="rvp-learn-list">'
                        '<div class="rvp-learn-card"><div class="rvp-learn-no">01</div><div class="rvp-learn-b">%s</div></div>'
                        '</div></div>' % (_html_mod.escape(_plain_text(m_one.group(1))), m_one.group(2).strip())
                    )
                    continue

            groups.append('<div class="rvp-ver-body">%s</div>' % raw_p)

        return ('<div class="rvp-ledger" aria-label="三问假设核销与复盘总结">%s</div>' % "".join(groups)) if groups else m.group(0)

    return q_re.sub(_repl, html)


def _news_verdict_pill(verify_text):
    t = _plain_text(verify_text)
    has_neg = any(k in t for k in ("没有认账", "没认账", "未认账", "不认账", "未获份额认账", "无资金响应", "没有响应", "被无视"))
    has_pos_strong = any(k in t for k in ("强烈认账", "局部认账", "全面认账"))
    if has_pos_strong and has_neg:
        return '<span class="rvp-pill rvp-pill-gold">局部认账 · 分化</span>'
    if has_neg:
        if "利好兑现" in t:
            return '<span class="rvp-pill rvp-pill-gold">利好兑现 · 未认账</span>'
        return '<span class="rvp-pill rvp-pill-gray">未认账</span>'
    if "全面认账" in t and any(k in t for k in ("抢跑", "提前")):
        return '<span class="rvp-pill rvp-pill-red">全面认账 · 抢跑</span>'
    if any(k in t for k in ("利好彻底兑现", "利好兑现", "反抽兑现")):
        return '<span class="rvp-pill rvp-pill-gold">利好兑现</span>'
    if "只走了前半段" in t or "钱没来" in t or "利空出尽" in t:
        return '<span class="rvp-pill rvp-pill-gold">价涨钱走 · 利空出尽</span>' if "钱没来" in t else '<span class="rvp-pill rvp-pill-gold">利空出尽</span>'
    if "提前定价" in t or "提前布局" in t:
        return '<span class="rvp-pill rvp-pill-green">提前定价</span>'
    if any(k in t for k in ("弱认账", "微幅认账", "小幅认账")):
        return '<span class="rvp-pill rvp-pill-gold">局部/弱认账</span>'
    if "方向上是一致的" in t or "方向一致" in t:
        return '<span class="rvp-pill rvp-pill-gold">方向一致 · 待验</span>'
    return '<span class="rvp-pill rvp-pill-red">资金认账</span>' if "认账" in t else ""


def _split_numbered_post_cards(body_html):
    """把「盘后与外盘增量：① ... ② ... ③ ...」拆成双列卡片网格。"""
    chunks = re.split(r"(?=[①②③④⑤⑥])", body_html)
    items = [c.strip().rstrip("；;") for c in chunks if c.strip() and c.strip()[0] in "①②③④⑤⑥"]
    if len(items) < 2:
        return ""
    cards = []
    for it in items:
        mark = it[0]
        rest = it[1:].strip()
        m_kv = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:→]?\s*([\s\S]*)$", rest)
        if m_kv:
            k_txt = _plain_text(m_kv.group(1)).rstrip("：:")
            v_html = _colorize_html_numbers(m_kv.group(2).strip())
            cards.append('<div class="rvp-post-card"><div class="rvp-post-k">%s %s</div><div class="rvp-post-v">%s</div></div>'
                         % (mark, _html_mod.escape(k_txt), v_html))
        else:
            cards.append('<div class="rvp-post-card"><div class="rvp-post-v">%s</div></div>' % _colorize_html_numbers(it))
    return '<div class="rvp-post-hd">盘后与外盘增量（影响明日开盘）</div><div class="rvp-post-grid">%s</div>' % "".join(cards)


def _transform_news_section(html):
    sec_re = re.compile(r'<section class="sec[^"]*tone-news">[\s\S]*?</section>')

    def _sec_repl(sm):
        sec = sm.group(0)
        drv_re = re.compile(r"(<p>\s*<strong>[^<]*核心驱动[^<]*</strong>[^<]*</p>\s*)<(ul|ol)>([\s\S]*?)</\2>")
        plain_ul_re = re.compile(r"<(ul|ol)>([\s\S]*?)</\1>")

        def _build_news_list(hd, inner):
            lis = re.findall(r"<li>([\s\S]*?)</li>", inner)
            if not lis:
                return None
            cards, post_html, card_idx = [], "", 0
            for li in lis:
                body = re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", li.strip())
                m_post_li = re.match(r"^\s*<strong>([^<]*(?:盘后|影响明日开盘)[^<]*)</strong>\s*[：:]\s*([\s\S]+)$", body)
                if m_post_li and "①" in m_post_li.group(2) and "②" in m_post_li.group(2):
                    grid = _split_numbered_post_cards(m_post_li.group(2))
                    if grid:
                        post_html += grid
                        continue

                card_idx += 1
                m_ver = re.search(r"→\s*(资金验证|份额验证)\s*[：:]\s*([\s\S]+)$", body)
                ver_lb = m_ver.group(1) if m_ver else "资金验证"
                verify_html = m_ver.group(2).strip() if m_ver else ""
                before_ver = body[:m_ver.start()].strip() if m_ver else body

                chain_lb, chain_html, event_html = "传导链", "", before_ver
                m_ch = re.search(r"→\s*(传导链|受益链|受损链|影响链)\s*[：:]\s*([\s\S]+)$", before_ver)
                if m_ch:
                    chain_lb, chain_html, event_html = m_ch.group(1), m_ch.group(2).strip(), before_ver[:m_ch.start()].strip()
                else:
                    m_nl = re.search(r"\n\s*→\s*([\s\S]+)$", before_ver)
                    if m_nl:
                        chain_lb, chain_html, event_html = "拆解", m_nl.group(1).strip(), before_ver[:m_nl.start()].strip()
                    else:
                        m_ch2 = re.search(r"(</strong>)\s*→\s*([\s\S]+)$", before_ver)
                        if m_ch2:
                            chain_html, event_html = m_ch2.group(2).strip(), before_ver[:m_ch2.end(1)].strip()

                m_ev = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]+)$", event_html)
                if m_ev:
                    ev_title, ev_detail = m_ev.group(1).strip(), m_ev.group(2).strip()
                else:
                    m_pure = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*$", event_html)
                    ev_title, ev_detail = (m_pure.group(1).strip() if m_pure else event_html.strip()), ""

                pill = _news_verdict_pill(verify_html or chain_html)
                tracks = []
                if ev_detail:
                    tracks.append('<div class="rvp-news-tr"><span class="rvp-news-lb">明细</span><div class="rvp-news-v">%s</div></div>' % ev_detail)
                if chain_html:
                    tracks.append('<div class="rvp-news-tr"><span class="rvp-news-lb">%s</span><div class="rvp-news-v">%s</div></div>'
                                  % (_html_mod.escape(chain_lb), re.sub(r"\n\s*→\s*", "<br>→ ", chain_html)))
                if verify_html:
                    tracks.append('<div class="rvp-news-tr is-verify"><span class="rvp-news-lb">%s</span><div class="rvp-news-v">%s</div></div>'
                                  % (_html_mod.escape(ver_lb), _colorize_html_numbers(verify_html)))
                cards.append(
                    '<article class="rvp-news-card"><div class="rvp-news-top"><span class="rvp-news-no">%02d</span>'
                    '<div class="rvp-news-title">%s</div>%s</div>%s</article>'
                    % (card_idx, ev_title, pill, ('<div class="rvp-news-tracks">%s</div>' % "".join(tracks)) if tracks else "")
                )
            if not cards and not post_html:
                return None
            return hd + ('<div class="rvp-news-list">%s</div>' % "".join(cards) if cards else "") + post_html

        if drv_re.search(sec):
            sec = drv_re.sub(lambda dm: _build_news_list(dm.group(1), dm.group(3)) or dm.group(0), sec, count=1)
        else:
            sec = plain_ul_re.sub(lambda dm: _build_news_list("", dm.group(2)) or dm.group(0), sec, count=1)

        post_re = re.compile(r"(<p>\s*<strong>[^<]*盘后增量[^<]*</strong>[^<]*</p>\s*)<ul>([\s\S]*?)</ul>")

        def _post_repl(pm):
            lis = re.findall(r"<li>([\s\S]*?)</li>", pm.group(2))
            if len(lis) < 2:
                return pm.group(0)
            cards = []
            for li in lis:
                li_c = re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", li.strip())
                mm = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]*)$", li_c)
                if mm:
                    cards.append('<div class="rvp-post-card"><div class="rvp-post-k">%s</div><div class="rvp-post-v">%s</div></div>'
                                 % (_html_mod.escape(_plain_text(mm.group(1))), mm.group(2).strip()))
                else:
                    cards.append('<div class="rvp-post-card"><div class="rvp-post-v">%s</div></div>' % li_c)
            return pm.group(1) + '<div class="rvp-post-grid">%s</div>' % "".join(cards)

        return post_re.sub(_post_repl, sec, count=1)

    return sec_re.sub(_sec_repl, html)


def _transform_watch_and_check(html):
    def _split_lead_li(li):
        body = re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", li.strip())
        m = re.match(r"^\s*(⭐\s*)?<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]*)$", body)
        if m:
            return bool(m.group(1)), m.group(2).strip(), m.group(3).strip()
        return ("⭐" in body[:6]), "", body

    def _sub_watch(sec):
        def _ol_sub(om):
            if "<ul>" in om.group(2) or "<ol>" in om.group(2):
                return om.group(0)
            lis = re.findall(r"<li>([\s\S]*?)</li>", om.group(2))
            if not lis:
                return om.group(0)
            out = []
            for idx, li in enumerate(lis, 1):
                is_star, title_h, body_h = _split_lead_li(li)
                if title_h and "⭐" in title_h:
                    is_star, title_h = True, title_h.replace("⭐", "").strip()
                cls = " is-star" if is_star else ""
                pill = '<span class="rvp-pill rvp-pill-red" style="margin-left:auto">核心开关</span>' if is_star else ""
                t_show = title_h or ("观察项 %02d" % idx)
                b_show = body_h if title_h else (body_h.replace("⭐", "").strip() if is_star else body_h)
                out.append(
                    '<article class="rvp-watch-card%s"><div class="rvp-watch-top"><span class="rvp-watch-no">%02d</span>'
                    '<div class="rvp-watch-title">%s</div>%s</div><div class="rvp-watch-body">%s</div></article>'
                    % (cls, idx, t_show, pill, _colorize_html_numbers(b_show))
                )
            return '<div class="rvp-watch-list">%s</div>' % "".join(out)
        return re.sub(r"<(ol|ul)>([\s\S]*?)</\1>", _ol_sub, sec, count=1)

    def _sub_check(sec):
        def _ul_sub(om):
            if "<ul>" in om.group(2) or "<ol>" in om.group(2):
                return om.group(0)
            lis = re.findall(r"<li>([\s\S]*?)</li>", om.group(2))
            if not lis:
                return om.group(0)
            out, cur_grp, idx = [], "", 0
            for li in lis:
                _star, title_h, body_h = _split_lead_li(li)
                tp = _plain_text(title_h)
                if title_h and not body_h.strip() and any(k in tp for k in ("缺口", "存疑")):
                    cur_grp = "err" if "缺口" in tp else "warn"
                    out.append('<div class="rvp-check-grp-hd is-%s">%s</div>' % (cur_grp, title_h))
                    continue
                idx += 1
                plain_all = _plain_text(title_h or body_h[:40])
                if not title_h and plain_all.startswith(("（注", "(注")):
                    cls = " is-note"
                    hd_show = "口径注记"
                elif "⚠" in plain_all or "故障" in plain_all or cur_grp == "err":
                    cls = " is-err"
                    hd_show = title_h or ("自查项 %02d" % idx)
                elif any(k in plain_all for k in ("缺口", "存疑", "过期", "缺失")) or cur_grp == "warn":
                    cls = " is-warn"
                    hd_show = title_h or ("自查项 %02d" % idx)
                elif any(k in plain_all for k in ("认识", "待办", "新增")):
                    cls = " is-note"
                    hd_show = title_h or ("自查项 %02d" % idx)
                else:
                    cls = ""
                    hd_show = title_h or ("自查项 %02d" % idx)
                out.append(
                    '<article class="rvp-check-card%s"><div class="rvp-check-hd"><span class="rvp-check-no">%02d</span>'
                    '<span>%s</span></div><div class="rvp-check-body">%s</div></article>'
                    % (cls, idx, hd_show, _colorize_html_numbers(body_h))
                )
            return '<div class="rvp-check-list">%s</div>' % "".join(out)
        return re.sub(r"<(ol|ul)>([\s\S]*?)</\1>", _ul_sub, sec, count=1)

    html = re.sub(r'<section class="sec[^"]*tone-watch">[\s\S]*?</section>',
                  lambda sm: _sub_watch(sm.group(0)), html)
    return re.sub(r'<section class="sec[^"]*tone-check">[\s\S]*?</section>',
                  lambda sm: _sub_check(sm.group(0)), html)


def _format_keycard_tri(kc_html):
    """把「📌 三件事：①...②...③...」拆成编号微列表，三秒可读。"""
    m = re.match(r'^<div class="keycard"><p>([\s\S]*?)</p></div>$', kc_html.strip())
    if not m:
        return kc_html
    inner = m.group(1)
    if "①" not in inner or "②" not in inner:
        return kc_html
    m_hd = re.match(r"^([\s\S]*?<strong>[^<]*三件事[^<]*</strong>\s*[：:]?\s*)([\s\S]+)$", inner)
    if not m_hd:
        return kc_html
    hd_html = m_hd.group(1).strip().rstrip("：:")
    chunks = re.split(r"(?=[①②③④])", m_hd.group(2))
    items = [c.strip().rstrip("；;") for c in chunks if c.strip() and c.strip()[0] in "①②③④"]
    if len(items) < 2:
        return kc_html
    lis = "".join(
        '<li><span class="rvp-tri-no">%02d</span><span>%s</span></li>'
        % (i, _colorize_html_numbers(it[1:].strip()))
        for i, it in enumerate(items, 1)
    )
    return '<div class="keycard"><div class="rvp-tri-hd">%s</div><ul class="rvp-tri-list">%s</ul></div>' % (hd_html, lis)


def _hoist_conclusion_hero(html):
    """把 🎯 一句话 / 📌 三件事 / 🚨 次日方向 提升到正文最顶部作为首屏英雄结论带。"""
    trio_re = re.compile(
        r'(<div class="takeaway">[\s\S]*?</div>)'
        r'(?:\s*(<div class="keycard">[\s\S]*?</div>))?'
        r'(?:\s*(<div class="alert">[\s\S]*?</div>))?'
    )
    m = trio_re.search(html)
    if not m:
        return html
    tk, kc, al = m.group(1), m.group(2) or "", m.group(3) or ""
    if not kc and not al:
        return html
    if kc:
        kc = _format_keycard_tri(kc)
    sub = ('<div class="rvp-hero-sub">%s%s</div>' % (kc, al)) if (kc and al) else (kc or al)
    hero = '<div class="rvp-hero" aria-label="核心结论总览">%s%s</div>' % (tk, sub)
    cleaned = html[:m.start()] + html[m.end():]
    sec_i = cleaned.find("<section")
    if sec_i < 0:
        return hero + "\n" + cleaned.lstrip()
    return cleaned[:sec_i] + hero + "\n" + cleaned[sec_i:]


def _enhance_dense_paragraphs(html):
    """兜底拆分超过 150 字的密集长段落为「首句提纲 + 清爽要点列表」，避免任何外部/AI 复盘出现文字墙。"""
    sec_re = re.compile(r'(<section class="sec[^"]*">)([\s\S]*?)(</section>)')
    p_re = re.compile(r"<p>([\s\S]*?)</p>")

    def _split_dense_p(pm):
        inner = pm.group(1).strip()
        if any(tag in inner for tag in ("<table", "<div", "<ul", "<ol", "rvp-")):
            return pm.group(0)
        plain = _plain_text(inner)
        if len(plain) < 110:
            return pm.group(0)
        has_enum = bool(re.search(r"第一[，、]|第二[，、]|一是|二是|①|②", plain))
        semi_n = plain.count("；")
        sent_n = plain.count("。")
        if not (has_enum or (semi_n >= 2 and len(plain) >= 130) or (sent_n >= 3 and len(plain) >= 170)):
            return pm.group(0)
        # 按句号/分号拆分并保留数字上色
        sents = [x.strip() for x in re.split(r"(?<=[。！？])", inner) if x.strip()]
        if len(sents) < 2:
            sents = [x.strip().rstrip("；;") for x in inner.split("；") if x.strip()]
        if len(sents) < 2:
            return pm.group(0)
        lead = _colorize_html_numbers(sents[0])
        rest = " ".join(sents[1:])
        raw_items = []
        for seg in re.split(r"(?<=[。！？；])", rest):
            seg = seg.strip().rstrip("；;")
            if not seg:
                continue
            for sub in re.split(r"(?=(?:第一[，、]|第二[，、]|第三[，、]|一是|二是|三是|①|②|③))", seg):
                sub = sub.strip().rstrip("；;")
                if not sub:
                    continue
                if raw_items and len(_plain_text(sub)) < 24 and not _plain_text(raw_items[-1]).endswith(("：", ":")):
                    raw_items[-1] = raw_items[-1].rstrip("。") + "，" + sub
                else:
                    raw_items.append(sub)
        if not raw_items:
            return pm.group(0)
        merged_items = []
        idx_i = 0
        while idx_i < len(raw_items):
            cur_it = raw_items[idx_i]
            if _plain_text(cur_it).endswith(("：", ":")) and idx_i + 1 < len(raw_items):
                merged_items.append(cur_it + raw_items[idx_i + 1])
                idx_i += 2
            else:
                merged_items.append(cur_it)
                idx_i += 1
        if len(merged_items) > 6:
            merged_items = merged_items[:5] + ["；".join(merged_items[5:])]
        lis = "".join("<li>%s</li>" % _colorize_html_numbers(it) for it in merged_items)
        return (
            '<div class="rvp-prose-card">'
            '<div class="rvp-prose-lead">%s</div>'
            '<ul class="rvp-prose-list">%s</ul>'
            '</div>'
        ) % (lead, lis)

    def _sec_repl(sm):
        head, body, tail = sm.group(1), sm.group(2), sm.group(3)
        # 仅对不在 div/article/table/details 内部的顶层 <p> 做兜底拆分
        parts = re.split(r'(<(?:div|article|table|details|blockquote)\b[\s\S]*?</(?:div|article|table|details|blockquote)>)', body)
        for i in range(0, len(parts), 2):
            parts[i] = p_re.sub(_split_dense_p, parts[i])
        return head + "".join(parts) + tail

    return sec_re.sub(_sec_repl, html)
