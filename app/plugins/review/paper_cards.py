# -*- coding: utf-8 -*-
"""review 纸面首屏英雄区、三问台账、消息面驱动与盯盘/自查卡片变换。"""
from __future__ import annotations

import html as _html_mod
import re

from app.shared.plugin_kit import load_sibling_module

_T = load_sibling_module(__file__, __package__ or "", "review", "paper_tables")
_plain_text, _colorize_html_numbers = _T._plain_text, _T._colorize_html_numbers
_UNWRAP_P = lambda s: re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", s.strip())
_PILL = lambda cls, txt: f'<span class="rvp-pill rvp-pill-{cls}">{txt}</span>'
_LG_GRP = lambda hd, cls, inner: f'<div class="rvp-lg-group"><div class="rvp-lg-hd">{hd}</div><div class="{cls}">{inner}</div></div>'
_POST_CARD = lambda k, v: f'<div class="rvp-post-card">{f"<div class=\"rvp-post-k\">{k}</div>" if k else ""}<div class="rvp-post-v">{v}</div></div>'
_LIS_RE = re.compile(r"<li>([\s\S]*?)</li>")
_STRONG_KV_RE = re.compile(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]*)$")


def _hang_card_html(line):
    m = re.match(r"^<strong>(H\d{6,8}-\d+)</strong>\s*[：:]?\s*([\s\S]*)$", line)
    inner = (f'<span class="rvp-hang-id">{_html_mod.escape(m.group(1))}</span>{_colorize_html_numbers(m.group(2).strip())}'
             if m else _colorize_html_numbers(line))
    return f'<div class="rvp-hang-card">{inner}</div>'


def _parse_ledger_blocks(inner):
    tokens, blocks, i = re.findall(r"<(p|ul|ol)\b[^>]*>([\s\S]*?)</\1>", inner), [], 0
    while i < len(tokens):
        tag, content = tokens[i]
        if tag == "p":
            if i + 1 < len(tokens) and tokens[i + 1][0] in ("ul", "ol"):
                blocks.append((content.strip(), [_UNWRAP_P(x) for x in _LIS_RE.findall(tokens[i + 1][1])]))
                i += 2
                continue
            blocks.append((content.strip(), [ln.strip() for ln in content.split("\n") if ln.strip()]))
        i += 1
    return blocks


def _transform_q3_ledger(html):
    def _repl(m):
        inner = m.group(1)
        if not any(k in inner for k in ("昨日核销", "今天真正学到的", "今日新挂")) or not (blocks := _parse_ledger_blocks(inner)):
            return m.group(0)
        groups = []
        for raw_p, items in blocks:
            if not items:
                continue
            first = items[0] if raw_p != items[0] and len(items) > 1 and "\n" in raw_p else raw_p.split("\n")[0].strip()
            head_plain, sub_items = _plain_text(first), (items if ("\n" not in raw_p and items != [raw_p]) else items[1:])

            if head_plain.startswith("今日新挂"):
                m_h = re.match(r"^(<strong>[^<]+</strong>)\s*[：:]\s*([\s\S]+)$", raw_p.strip())
                parts = [x.strip() for x in re.split(r"[；;](?=\s*<strong>H\d)", m_h.group(2).strip()) if x.strip()] if m_h else []
                if parts and any(re.match(r"^<strong>H\d{6,8}-\d+</strong>", pt) for pt in parts):
                    groups.append(_LG_GRP(_html_mod.escape(_plain_text(m_h.group(1))), "rvp-hang-grid", "".join(_hang_card_html(pt) for pt in parts)))
                    continue
                if sub_items:
                    groups.append(_LG_GRP(_html_mod.escape(head_plain), "rvp-hang-grid", "".join(_hang_card_html(re.sub(r"^[-*•]\s+", "", ln)) for ln in sub_items)))
                    continue
            elif head_plain.startswith("昨日核销") and sub_items:
                m_sub = re.match(r"^昨日核销\s*[（(]([^）)]+)[）)]", head_plain)
                hd = "昨日核销" + (f" <small>{_html_mod.escape(m_sub.group(1))}</small>" if m_sub else "")
                def _ver_card(ln):
                    ml = re.match(r"^<strong>([\s\S]*?)</strong>\s*([\s\S]*)$", re.sub(r"^[-*•]\s+", "", ln))
                    lead_raw, body_raw = (ml.group(1).strip(), ml.group(2).strip()) if ml else (re.sub(r"^[-*•]\s+", "", ln), "")
                    cls, pill = (("is-hit", _PILL("green", "命中")) if "✅" in lead_raw else ("is-miss", _PILL("red", "未命中")) if "❌" in lead_raw
                                 else ("is-void", _PILL("gray", "作废") if ("⚪" in lead_raw or "作废" in lead_raw) else ""))
                    ls = re.sub(r"\s*·\s*[（(]([^）)]+)[）)]\s*$", r" · \1", re.sub(r"\s*·\s*(?:未命中|命中|作废)[，,、\s]*", " · ",
                                re.sub(r"\s*·\s*(?:未命中|命中|作废)\s*$", "", re.sub(r"\s*→\s*(?:✅|❌|⚪)\s*", " · ", lead_raw).strip(" 。"))))
                    return f'<div class="rvp-ver-card {cls}"><div class="rvp-ver-top">{pill}<span>{ls}</span></div>{f"<div class=\"rvp-ver-body\">{_colorize_html_numbers(body_raw)}</div>" if body_raw else ""}</div>'
                groups.append(_LG_GRP(hd, "rvp-ver-list", "".join(_ver_card(ln) for ln in sub_items)))
                continue
            elif "学到的" in head_plain:
                if sub_items:
                    m_sub = re.search(r"[（(]([^）)]+)[）)]", head_plain)
                    hd = _html_mod.escape(re.sub(r"[（(][^）)]+[）)]", "", head_plain).strip()) + (f" <small>{_html_mod.escape(m_sub.group(1))}</small>" if m_sub else "")
                    def _learn_card(idx, ln):
                        cl = re.sub(r"^\d+\.\s+", "", ln)
                        ml = re.match(r"^<strong>((?:(?!</strong>).)*?)</strong>\s*([\s\S]*)$", cl)
                        th, bh = (ml.group(1).strip(), ml.group(2).strip()) if ml else (cl, "")
                        return f'<div class="rvp-learn-card"><div class="rvp-learn-no">{idx:02d}</div><div><div class="rvp-learn-t">{th}</div>{f"<div class=\"rvp-learn-b\">{_colorize_html_numbers(bh)}</div>" if bh else ""}</div></div>'
                    groups.append(_LG_GRP(hd, "rvp-learn-list", "".join(_learn_card(i, ln) for i, ln in enumerate(sub_items, 1))))
                    continue
                if m_one := re.match(r"^\s*<strong>([^<]*学到的[^<]*)</strong>\s*[：:]\s*([\s\S]+)$", raw_p.strip()):
                    groups.append(_LG_GRP(_html_mod.escape(_plain_text(m_one.group(1))), "rvp-learn-list",
                                          f'<div class="rvp-learn-card"><div class="rvp-learn-no">01</div><div class="rvp-learn-b">{m_one.group(2).strip()}</div></div>'))
                    continue
            groups.append(f'<div class="rvp-ver-body">{raw_p}</div>')
        return f'<div class="rvp-ledger" aria-label="三问假设核销与复盘总结">{"".join(groups)}</div>' if groups else m.group(0)
    return re.sub(r'<div class="(?:quote|meta)">([\s\S]*?)</div>', _repl, html)


def _news_verdict_pill(verify_text):
    t = _plain_text(verify_text)
    if any(k in t for k in ("没有认账", "没认账", "未认账", "不认账", "未获份额认账", "无资金响应", "没有响应", "被无视")):
        if any(k in t for k in ("强烈认账", "局部认账", "全面认账")):
            return _PILL("gold", "局部认账 · 分化")
        return _PILL("gold", "利好兑现 · 未认账") if "利好兑现" in t else _PILL("gray", "未认账")
    rules = (
        ("全面认账" in t and any(k in t for k in ("抢跑", "提前")), "red", "全面认账 · 抢跑"),
        (any(k in t for k in ("利好彻底兑现", "利好兑现", "反抽兑现")), "gold", "利好兑现"),
        ("钱没来" in t, "gold", "价涨钱走 · 利空出尽"), ("只走了前半段" in t or "利空出尽" in t, "gold", "利空出尽"),
        ("提前定价" in t or "提前布局" in t, "green", "提前定价"),
        (any(k in t for k in ("弱认账", "微幅认账", "小幅认账")), "gold", "局部/弱认账"),
        ("方向上是一致的" in t or "方向一致" in t, "gold", "方向一致 · 待验"), ("认账" in t, "red", "资金认账"),
    )
    return next((_PILL(cls, txt) for cond, cls, txt in rules if cond), "")


def _split_numbered_post_cards(body_html):
    items = [c.strip().rstrip("；;") for c in re.split(r"(?=[①②③④⑤⑥])", body_html) if c.strip() and c.strip()[0] in "①②③④⑤⑥"]
    if len(items) < 2:
        return ""
    cards = [
        (_POST_CARD(f'{it[0]} {_html_mod.escape(_plain_text(m.group(1)).rstrip("：:"))}', _colorize_html_numbers(m.group(2).strip()))
         if (m := re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:→]?\s*([\s\S]*)$", it[1:].strip()))
         else _POST_CARD("", _colorize_html_numbers(it)))
        for it in items
    ]
    return f'<div class="rvp-post-hd">盘后与外盘增量（影响明日开盘）</div><div class="rvp-post-grid">{"".join(cards)}</div>'


def _transform_news_section(html):
    drv_re = re.compile(r"(<p>\s*<strong>[^<]*核心驱动[^<]*</strong>[^<]*</p>\s*)<(ul|ol)>([\s\S]*?)</\2>")
    tr = lambda lb, val, cls="": f'<div class="rvp-news-tr{cls}"><span class="rvp-news-lb">{_html_mod.escape(lb)}</span><div class="rvp-news-v">{val}</div></div>'

    def _sec_repl(sm):
        sec = sm.group(0)

        def _build_news_list(hd, inner):
            cards, post_html, card_idx = [], "", 0
            for li in _LIS_RE.findall(inner):
                body = _UNWRAP_P(li)
                m_post = re.match(r"^\s*<strong>([^<]*(?:盘后|影响明日开盘)[^<]*)</strong>\s*[：:]\s*([\s\S]+)$", body)
                if m_post and "①" in m_post.group(2) and "②" in m_post.group(2) and (grid := _split_numbered_post_cards(m_post.group(2))):
                    post_html += grid
                    continue
                card_idx += 1
                m_ver = re.search(r"→\s*(资金验证|份额验证)\s*[：:]\s*([\s\S]+)$", body)
                ver_lb, verify_html = (m_ver.group(1), m_ver.group(2).strip()) if m_ver else ("资金验证", "")
                before, chain_lb, chain_html = (body[:m_ver.start()].strip() if m_ver else body), "传导链", ""
                event_html = before
                if m_ch := re.search(r"→\s*(传导链|受益链|受损链|影响链)\s*[：:]\s*([\s\S]+)$", before):
                    chain_lb, chain_html, event_html = m_ch.group(1), m_ch.group(2).strip(), before[:m_ch.start()].strip()
                elif m_nl := re.search(r"\n\s*→\s*([\s\S]+)$", before):
                    chain_lb, chain_html, event_html = "拆解", m_nl.group(1).strip(), before[:m_nl.start()].strip()
                elif m_ch2 := re.search(r"(</strong>)\s*→\s*([\s\S]+)$", before):
                    chain_html, event_html = m_ch2.group(2).strip(), before[:m_ch2.end(1)].strip()
                if m_ev := _STRONG_KV_RE.match(event_html):
                    ev_title, ev_detail = m_ev.group(1).strip(), m_ev.group(2).strip()
                else:
                    m_p = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*$", event_html)
                    ev_title, ev_detail = (m_p.group(1).strip() if m_p else event_html.strip()), ""
                tracks = (([tr("明细", ev_detail)] if ev_detail else [])
                          + ([tr(chain_lb, re.sub(r"\n\s*→\s*", "<br>→ ", chain_html))] if chain_html else [])
                          + ([tr(ver_lb, _colorize_html_numbers(verify_html), " is-verify")] if verify_html else []))
                cards.append(f'<article class="rvp-news-card"><div class="rvp-news-top"><span class="rvp-news-no">{card_idx:02d}</span><div class="rvp-news-title">{ev_title}</div>{_news_verdict_pill(verify_html or chain_html)}</div>{f"<div class=\"rvp-news-tracks\">{"".join(tracks)}</div>" if tracks else ""}</article>')
            return (hd + (f'<div class="rvp-news-list">{"".join(cards)}</div>' if cards else "") + post_html) if (cards or post_html) else None

        sec = (drv_re.sub(lambda dm: _build_news_list(dm.group(1), dm.group(3)) or dm.group(0), sec, count=1) if drv_re.search(sec)
               else re.sub(r"<(ul|ol)>([\s\S]*?)</\1>", lambda dm: _build_news_list("", dm.group(2)) or dm.group(0), sec, count=1))

        def _post_repl(pm):
            if len(lis := _LIS_RE.findall(pm.group(2))) < 2:
                return pm.group(0)
            cards = [(_POST_CARD(_html_mod.escape(_plain_text(mm.group(1))), mm.group(2).strip())
                      if (mm := _STRONG_KV_RE.match(_UNWRAP_P(li))) else _POST_CARD("", _UNWRAP_P(li))) for li in lis]
            return pm.group(1) + f'<div class="rvp-post-grid">{"".join(cards)}</div>'
        return re.sub(r"(<p>\s*<strong>[^<]*盘后增量[^<]*</strong>[^<]*</p>\s*)<ul>([\s\S]*?)</ul>", _post_repl, sec, count=1)
    return re.sub(r'<section class="sec[^"]*tone-news">[\s\S]*?</section>', _sec_repl, html)


def _transform_watch_and_check(html):
    def _split_li(li):
        body = _UNWRAP_P(li)
        if m := re.match(r"^\s*(⭐\s*)?<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]*)$", body):
            return bool(m.group(1)), m.group(2).strip(), m.group(3).strip()
        return ("⭐" in body[:6]), "", body

    def _replace_sec_list(src, tone, render_items):
        return re.sub(rf'<section class="sec[^"]*tone-{tone}">[\s\S]*?</section>',
                      lambda sm: re.sub(r"<(ol|ul)>([\s\S]*?)</\1>",
                                        lambda om: om.group(0) if ("<ul>" in om.group(2) or "<ol>" in om.group(2) or not (lis := _LIS_RE.findall(om.group(2)))) else render_items(lis),
                                        sm.group(0), count=1), src)

    def _render_watch(lis):
        out = []
        for idx, li in enumerate(lis, 1):
            star, th, bh = _split_li(li)
            if th and "⭐" in th:
                star, th = True, th.replace("⭐", "").strip()
            pill = '<span class="rvp-pill rvp-pill-red" style="margin-left:auto">核心开关</span>' if star else ""
            b_show = bh if th else (bh.replace("⭐", "").strip() if star else bh)
            out.append(f'<article class="rvp-watch-card{" is-star" if star else ""}"><div class="rvp-watch-top"><span class="rvp-watch-no">{idx:02d}</span><div class="rvp-watch-title">{th or f"观察项 {idx:02d}"}</div>{pill}</div><div class="rvp-watch-body">{_colorize_html_numbers(b_show)}</div></article>')
        return f'<div class="rvp-watch-list">{"".join(out)}</div>'

    def _render_check(lis):
        out, cur_grp, idx = [], "", 0
        for li in lis:
            _, th, bh = _split_li(li)
            tp = _plain_text(th)
            if th and not bh.strip() and any(k in tp for k in ("缺口", "存疑")):
                cur_grp = "err" if "缺口" in tp else "warn"
                out.append(f'<div class="rvp-check-grp-hd is-{cur_grp}">{th}</div>')
                continue
            idx += 1
            pa = _plain_text(th or bh[:40])
            is_note_p = not th and pa.startswith(("（注", "(注"))
            cls = (" is-note" if is_note_p else " is-err" if ("⚠" in pa or "故障" in pa or cur_grp == "err")
                   else " is-warn" if (any(k in pa for k in ("缺口", "存疑", "过期", "缺失")) or cur_grp == "warn")
                   else " is-note" if any(k in pa for k in ("认识", "待办", "新增")) else "")
            out.append(f'<article class="rvp-check-card{cls}"><div class="rvp-check-hd"><span class="rvp-check-no">{idx:02d}</span><span>{"口径注记" if is_note_p else (th or f"自查项 {idx:02d}")}</span></div><div class="rvp-check-body">{_colorize_html_numbers(bh)}</div></article>')
        return f'<div class="rvp-check-list">{"".join(out)}</div>'

    return _replace_sec_list(_replace_sec_list(html, "watch", _render_watch), "check", _render_check)


def _format_keycard_tri(kc_html):
    m = re.match(r'^<div class="keycard"><p>([\s\S]*?)</p></div>$', kc_html.strip())
    m_hd = re.match(r"^([\s\S]*?<strong>[^<]*三件事[^<]*</strong>\s*[：:]?\s*)([\s\S]+)$", m.group(1)) if (m and "①" in m.group(1) and "②" in m.group(1)) else None
    items = [c.strip().rstrip("；;") for c in re.split(r"(?=[①②③④])", m_hd.group(2)) if c.strip() and c.strip()[0] in "①②③④"] if m_hd else []
    if len(items) < 2:
        return kc_html
    lis = "".join(f'<li><span class="rvp-tri-no">{i:02d}</span><span>{_colorize_html_numbers(it[1:].strip())}</span></li>' for i, it in enumerate(items, 1))
    return f'<div class="keycard"><div class="rvp-tri-hd">{m_hd.group(1).strip().rstrip("：:")}</div><ul class="rvp-tri-list">{lis}</ul></div>'


def _hoist_conclusion_hero(html):
    m = re.search(r'(<div class="takeaway">[\s\S]*?</div>)(?:\s*(<div class="keycard">[\s\S]*?</div>))?(?:\s*(<div class="alert">[\s\S]*?</div>))?', html)
    if not m or not (m.group(2) or m.group(3)):
        return html
    tk, kc, al = m.group(1), _format_keycard_tri(m.group(2)) if m.group(2) else "", m.group(3) or ""
    hero = f'<div class="rvp-hero" aria-label="核心结论总览">{tk}{f"<div class=\"rvp-hero-sub\">{kc}{al}</div>" if (kc and al) else (kc or al)}</div>'
    cleaned = html[:m.start()] + html[m.end():]
    sec_i = cleaned.find("<section")
    return (hero + "\n" + cleaned.lstrip()) if sec_i < 0 else (cleaned[:sec_i] + hero + "\n" + cleaned[sec_i:])


def _enhance_dense_paragraphs(html):
    p_re = re.compile(r"<p>([\s\S]*?)</p>")
    def _split_dense_p(pm):
        inner, plain = pm.group(1).strip(), _plain_text(pm.group(1).strip())
        if (any(t in inner for t in ("<table", "<div", "<ul", "<ol", "rvp-")) or len(plain) < 110
                or not (re.search(r"第一[，、]|第二[，、]|一是|二是|①|②", plain)
                        or (plain.count("；") >= 2 and len(plain) >= 130) or (plain.count("。") >= 3 and len(plain) >= 170))):
            return pm.group(0)
        sents = [x.strip() for x in re.split(r"(?<=[。！？])", inner) if x.strip()]
        if len(sents) < 2:
            sents = [x.strip().rstrip("；;") for x in inner.split("；") if x.strip()]
        if len(sents) < 2:
            return pm.group(0)
        raw_items = []
        for seg in re.split(r"(?<=[。！？；])", " ".join(sents[1:])):
            for sub in re.split(r"(?=(?:第一[，、]|第二[，、]|第三[，、]|一是|二是|三是|①|②|③))", seg.strip().rstrip("；;")):
                if sub := sub.strip().rstrip("；;"):
                    if raw_items and len(_plain_text(sub)) < 24 and not _plain_text(raw_items[-1]).endswith(("：", ":")):
                        raw_items[-1] = raw_items[-1].rstrip("。") + "，" + sub
                    else:
                        raw_items.append(sub)
        if not raw_items:
            return pm.group(0)
        merged = []
        for it in raw_items:
            if merged and _plain_text(merged[-1]).endswith(("：", ":")):
                merged[-1] += it
            else:
                merged.append(it)
        merged = merged[:5] + ["；".join(merged[5:])] if len(merged) > 6 else merged
        lis = "".join(f"<li>{_colorize_html_numbers(it)}</li>" for it in merged)
        return f'<div class="rvp-prose-card"><div class="rvp-prose-lead">{_colorize_html_numbers(sents[0])}</div><ul class="rvp-prose-list">{lis}</ul></div>'
    def _sec_repl(sm):
        parts = re.split(r'(<(?:div|article|table|details|blockquote)\b[\s\S]*?</(?:div|article|table|details|blockquote)>)', sm.group(2))
        return sm.group(1) + "".join(p_re.sub(_split_dense_p, pt) if i % 2 == 0 else pt for i, pt in enumerate(parts)) + sm.group(3)
    return re.sub(r'(<section class="sec[^"]*">)([\s\S]*?)(</section>)', _sec_repl, html)
