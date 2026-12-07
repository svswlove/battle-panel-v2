# -*- coding: utf-8 -*-
"""review 纸面三问台账、消息面驱动与盯盘/自查卡片变换。"""
from __future__ import annotations

import html as _html_mod
import re

from app.shared.plugin_kit import load_sibling_module

_T = load_sibling_module(__file__, __package__ or "", "review", "paper_tables")
_plain_text = _T._plain_text


def _hang_card_html(line):
    m_id = re.match(r"^<strong>(H\d{6,8}-\d+)</strong>\s*([\s\S]*)$", line)
    if m_id:
        return '<div class="rvp-hang-card"><span class="rvp-hang-id">%s</span>%s</div>' % (
            _html_mod.escape(m_id.group(1)), m_id.group(2).strip())
    return '<div class="rvp-hang-card">%s</div>' % line


def _transform_q3_ledger(html):
    q_re = re.compile(r'<div class="quote">([\s\S]*?)</div>')

    def _repl(m):
        inner = m.group(1)
        if not any(k in inner for k in ("昨日核销", "今天真正学到的", "今日新挂")):
            return m.group(0)
        ps = re.findall(r"<p>([\s\S]*?)</p>", inner)
        if not ps:
            return m.group(0)

        groups = []
        for p in ps:
            lines = [ln.strip() for ln in p.split("\n") if ln.strip()]
            if not lines:
                continue
            head_plain = _plain_text(lines[0])

            if head_plain.startswith("今日新挂"):
                m_h = re.match(r"^(<strong>[^<]+</strong>)\s*[：:]\s*([\s\S]+)$", p.strip())
                if m_h:
                    parts = [x.strip() for x in re.split(r"[；;](?=\s*<strong>H\d)", m_h.group(2).strip()) if x.strip()]
                    if parts and any(re.match(r"^<strong>H\d{6,8}-\d+</strong>", pt) for pt in parts):
                        groups.append(
                            '<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div><div class="rvp-hang-grid">%s</div></div>'
                            % (_html_mod.escape(_plain_text(m_h.group(1))), "".join(_hang_card_html(pt) for pt in parts))
                        )
                        continue
                elif len(lines) >= 2:
                    cards = [_hang_card_html(re.sub(r"^[-*•]\s+", "", ln)) for ln in lines[1:]]
                    groups.append(
                        '<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div><div class="rvp-hang-grid">%s</div></div>'
                        % (_html_mod.escape(head_plain), "".join(cards))
                    )
                    continue

            if head_plain.startswith("昨日核销") and len(lines) >= 2:
                m_sub = re.match(r"^昨日核销\s*[（(]([^）)]+)[）)]", head_plain)
                hd_html = "昨日核销" + ((' <small>%s</small>' % _html_mod.escape(m_sub.group(1))) if m_sub else "")
                cards = []
                for ln in lines[1:]:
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
                                 % (cls, pill, lead_show, ('<div class="rvp-ver-body">%s</div>' % body_raw) if body_raw else ""))
                groups.append('<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div><div class="rvp-ver-list">%s</div></div>' % (hd_html, "".join(cards)))
                continue

            if "学到的" in head_plain and len(lines) >= 2:
                m_sub = re.search(r"[（(]([^）)]+)[）)]", head_plain)
                hd_title = re.sub(r"[（(][^）)]+[）)]", "", head_plain).strip()
                hd_html = _html_mod.escape(hd_title) + ((' <small>%s</small>' % _html_mod.escape(m_sub.group(1))) if m_sub else "")
                cards = []
                for idx, ln in enumerate(lines[1:], 1):
                    ln_c = re.sub(r"^\d+\.\s+", "", ln)
                    ml = re.match(r"^<strong>((?:(?!</strong>).)*?)</strong>\s*([\s\S]*)$", ln_c)
                    t_html, b_html = (ml.group(1).strip(), ml.group(2).strip()) if ml else (ln_c, "")
                    cards.append('<div class="rvp-learn-card"><div class="rvp-learn-no">%02d</div><div><div class="rvp-learn-t">%s</div>%s</div></div>'
                                 % (idx, t_html, ('<div class="rvp-learn-b">%s</div>' % b_html) if b_html else ""))
                groups.append('<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div><div class="rvp-learn-list">%s</div></div>' % (hd_html, "".join(cards)))
                continue

            if "学到的" in head_plain and len(lines) == 1:
                m_one = re.match(r"^\s*<strong>([^<]*学到的[^<]*)</strong>\s*[：:]\s*([\s\S]+)$", p.strip())
                if m_one:
                    groups.append(
                        '<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div><div class="rvp-learn-list">'
                        '<div class="rvp-learn-card"><div class="rvp-learn-no">01</div><div class="rvp-learn-b">%s</div></div>'
                        '</div></div>' % (_html_mod.escape(_plain_text(m_one.group(1))), m_one.group(2).strip())
                    )
                    continue

            groups.append('<div class="rvp-ver-body">%s</div>' % p)

        return ('<div class="rvp-ledger" aria-label="三问假设核销与复盘总结">%s</div>' % "".join(groups)) if groups else m.group(0)

    return q_re.sub(_repl, html)


def _news_verdict_pill(verify_text):
    t = _plain_text(verify_text)
    if any(k in t for k in ("没有认账", "没认账", "未认账", "不认账", "无资金响应", "没有响应")):
        return '<span class="rvp-pill rvp-pill-gray">未认账</span>'
    if any(k in t for k in ("利好彻底兑现", "利好兑现")):
        return '<span class="rvp-pill rvp-pill-gold">利好兑现</span>'
    if "只走了前半段" in t or "钱没来" in t or "利空出尽" in t:
        return '<span class="rvp-pill rvp-pill-gold">价涨钱走 · 利空出尽</span>' if "钱没来" in t else '<span class="rvp-pill rvp-pill-gold">利空出尽</span>'
    if "提前定价" in t or "提前布局" in t:
        return '<span class="rvp-pill rvp-pill-green">提前定价</span>'
    if "方向上是一致的" in t or "方向一致" in t:
        return '<span class="rvp-pill rvp-pill-gold">方向一致 · 待验</span>'
    return '<span class="rvp-pill rvp-pill-red">资金认账</span>' if "认账" in t else ""


def _transform_news_section(html):
    sec_re = re.compile(r'<section class="sec[^"]*tone-news">[\s\S]*?</section>')

    def _sec_repl(sm):
        sec = sm.group(0)
        drv_re = re.compile(r"(<p>\s*<strong>[^<]*核心驱动[^<]*</strong>[^<]*</p>\s*)<(ul|ol)>([\s\S]*?)</\2>")

        def _drv_repl(dm):
            hd, inner = dm.group(1), dm.group(3)
            lis = re.findall(r"<li>([\s\S]*?)</li>", inner)
            if not lis:
                return dm.group(0)
            cards = []
            for idx, li in enumerate(lis, 1):
                body = re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", li.strip())
                m_ver = re.search(r"→\s*资金验证\s*[：:]\s*([\s\S]+)$", body)
                verify_html = m_ver.group(1).strip() if m_ver else ""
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
                    tracks.append('<div class="rvp-news-tr is-verify"><span class="rvp-news-lb">资金验证</span><div class="rvp-news-v">%s</div></div>' % verify_html)
                cards.append(
                    '<article class="rvp-news-card"><div class="rvp-news-top"><span class="rvp-news-no">%02d</span>'
                    '<div class="rvp-news-title">%s</div>%s</div>%s</article>'
                    % (idx, ev_title, pill, ('<div class="rvp-news-tracks">%s</div>' % "".join(tracks)) if tracks else "")
                )
            return hd + '<div class="rvp-news-list">%s</div>' % "".join(cards)

        sec = drv_re.sub(_drv_repl, sec, count=1)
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

    def _sub_list(sec, list_cls, build_card):
        def _ol_sub(om):
            if "<ul>" in om.group(2) or "<ol>" in om.group(2):
                return om.group(0)
            lis = re.findall(r"<li>([\s\S]*?)</li>", om.group(2))
            if not lis:
                return om.group(0)
            return '<div class="%s">%s</div>' % (list_cls, "".join(build_card(i, _split_lead_li(li)) for i, li in enumerate(lis, 1)))
        return re.sub(r"<(ol|ul)>([\s\S]*?)</\1>", _ol_sub, sec, count=1)

    def _watch_card(idx, item):
        is_star, title_h, body_h = item
        if title_h and "⭐" in title_h:
            is_star, title_h = True, title_h.replace("⭐", "").strip()
        cls = " is-star" if is_star else ""
        pill = '<span class="rvp-pill rvp-pill-red" style="margin-left:auto">核心开关</span>' if is_star else ""
        t_show = title_h or ("观察项 %02d" % idx)
        b_show = body_h if title_h else (body_h.replace("⭐", "").strip() if is_star else body_h)
        return (
            '<article class="rvp-watch-card%s"><div class="rvp-watch-top"><span class="rvp-watch-no">%02d</span>'
            '<div class="rvp-watch-title">%s</div>%s</div><div class="rvp-watch-body">%s</div></article>'
            % (cls, idx, t_show, pill, b_show)
        )

    def _check_card(idx, item):
        _star, title_h, body_h = item
        tp = _plain_text(title_h or body_h[:40])
        cls = (" is-err" if ("⚠" in tp or "故障" in tp) else
               " is-warn" if any(k in tp for k in ("缺口", "存疑", "过期", "缺失")) else
               " is-note" if any(k in tp for k in ("认识", "待办", "新增")) else "")
        return (
            '<article class="rvp-check-card%s"><div class="rvp-check-hd"><span class="rvp-check-no">%02d</span>'
            '<span>%s</span></div><div class="rvp-check-body">%s</div></article>'
            % (cls, idx, title_h or ("自查项 %02d" % idx), body_h)
        )

    html = re.sub(r'<section class="sec[^"]*tone-watch">[\s\S]*?</section>',
                  lambda sm: _sub_list(sm.group(0), "rvp-watch-list", _watch_card), html)
    return re.sub(r'<section class="sec[^"]*tone-check">[\s\S]*?</section>',
                  lambda sm: _sub_list(sm.group(0), "rvp-check-list", _check_card), html)
