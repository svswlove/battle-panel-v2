# -*- coding: utf-8 -*-
"""review 纸面附录 A 六格判据与 HHI 柱图卡片变换。"""
from __future__ import annotations

import html as _html_mod
import re

from app.shared.plugin_kit import load_sibling_module

_T = load_sibling_module(__file__, __package__ or "", "review", "paper_tables")
_plain_text = _T._plain_text
_parse_float = _T._parse_float
_signed_cls = _T._signed_cls
_add_tag_cls = _T._add_tag_cls
_parse_html_table = _T._parse_html_table

_SIX_META = {
    "持续吸金": ("01", "c-up", "d5"),
    "冷门背离": ("02", "c-blue", "d5"),
    "冷门流入": ("02", "c-blue", "d5"),
    "强共振": ("03", "c-up", "limitup"),
    "共振流出": ("04", "c-dn", "d1"),
    "杠杆背离": ("05", "c-warn", "div"),
    "涨停集中": ("06", "c-warn", "hhi"),
}


def _norm_six_col(h):
    return re.sub(r"\s*[（(][^）)]*[）)]\s*$", "", (h or "").strip()).strip().lower()


def _colorize_six_table_cells(table_html):
    hm = re.search(r"<thead[^>]*>([\s\S]*?)</thead>", table_html)
    bm = re.search(r"<tbody[^>]*>([\s\S]*?)</tbody>", table_html)
    if not hm or not bm:
        return table_html
    ths = [_norm_six_col(_plain_text(x)) for x in re.findall(r"<th(?=[\s>])[\s\S]*?</th>", hm.group(1))]
    signed_cols = {i for i, h in enumerate(ths) if h in ("pct", "d1", "d5")}
    if not signed_cols:
        return table_html

    def _row_sub(rm):
        idx = [0]

        def _td_sub(tm):
            i = idx[0]
            idx[0] += 1
            cell = tm.group(0)
            if i not in signed_cols or "pct--" in cell:
                return cell
            cls = _signed_cls(_parse_float(_plain_text(cell)))
            return _add_tag_cls(cell, "td", cls) if cls else cell

        return re.sub(r"<td(?=[\s>])[\s\S]*?</td>", _td_sub, rm.group(0))

    new_body = re.sub(r"<tr(?=[\s>])[\s\S]*?</tr>", _row_sub, bm.group(1))
    return table_html[:bm.start(1)] + new_body + table_html[bm.end(1):]


def _build_sub_table(ths, rows_raw):
    head = "".join("<th>%s</th>" % _html_mod.escape(h) for h in ths)
    body = "\n".join("<tr>" + "".join(tds) + "</tr>" for tds in rows_raw)
    return _colorize_six_table_cells(
        '<div class="table-wrapper"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
        % (head, body)
    )


def _build_six_chips(cell_name, ths, rows_plain):
    if not rows_plain:
        return ""
    idx_map = {_norm_six_col(h): i for i, h in enumerate(ths)}
    bi = idx_map.get("板块", 0)
    pi, d1i, d5i = idx_map.get("pct"), idx_map.get("d1"), idx_map.get("d5")
    si = idx_map.get("state") if "state" in idx_map else idx_map.get("结构")
    zti = idx_map.get("涨停") if "涨停" in idx_map else idx_map.get("涨停家数")
    mode = _SIX_META.get(cell_name, ("", "", "d5"))[2]

    def _em(txt, prefix="", suf=""):
        if not txt or txt == "—":
            return ""
        cls = _signed_cls(_parse_float(txt))
        c_attr = (' class="%s"' % cls) if cls else ""
        return "<em%s>%s%s%s</em>" % (c_attr, _html_mod.escape(prefix), _html_mod.escape(txt), _html_mod.escape(suf))

    chips = []
    for r in rows_plain[:6]:
        nm = r[bi] if bi < len(r) else ""
        if not nm or nm in ("今日无", "无", "—"):
            continue
        pct_s = r[pi] if (pi is not None and pi < len(r)) else ""
        d1_s = r[d1i] if (d1i is not None and d1i < len(r)) else ""
        d5_s = r[d5i] if (d5i is not None and d5i < len(r)) else ""
        st_s = r[si] if (si is not None and si < len(r)) else ""
        zt_s = r[zti] if (zti is not None and zti < len(r)) else ""

        parts = [_html_mod.escape(nm)]
        if mode == "d5":
            parts.append(_em(d5_s, "d5 "))
        elif mode == "limitup":
            if pct_s and pct_s != "—":
                parts.append(_em(pct_s, "", "%" if "%" not in pct_s else ""))
            if zt_s and zt_s != "—":
                parts.append("<em>%s 家</em>" % _html_mod.escape(zt_s))
            if st_s and st_s != "多":
                parts.append('<span class="st">未转多</span>')
        elif mode == "d1":
            parts.append(_em(d1_s, "d1 "))
        elif mode == "div":
            if pct_s and pct_s != "—":
                parts.append(_em(pct_s, "", "%" if "%" not in pct_s else ""))
            if d1_s and d1_s != "—":
                parts.append(_em(d1_s, "d1 "))
        elif mode == "hhi":
            if zt_s and zt_s != "—":
                parts.append("<em>%s 家</em>" % _html_mod.escape(zt_s))
        else:
            parts.append(_em(d1_s or d5_s))
        chips.append('<span class="rv-psix-chip">%s</span>' % " ".join(p for p in parts if p))
    return "".join(chips)


def _build_hhi_svg(hhi_text, avg_val):
    pts = re.findall(r"(\d{1,2}-\d{1,2})\s+(\d+\.\d+)(?:\s*[（(]([^）)]+)[）)])?", hhi_text or "")
    if len(pts) < 3:
        return ""
    vals = [float(v) for _, v, _ in pts]
    vmax = max(vals + ([avg_val] if avg_val is not None else []) + [0.02]) * 1.15
    n, W, H, top, bot = len(pts), 216, 46, 4, 34
    bar_span = W / float(n)
    bar_w = max(14.0, min(26.0, bar_span * 0.62))
    els = [
        '<svg viewBox="0 0 %d %d" width="%d" height="%d" role="img" aria-label="HHI 近5日走势">'
        '<title>HHI 近 %d 日走势</title><desc>各日涨停集中度 HHI 柱图及均值虚线</desc>'
        % (W, H, W, H, n)
    ]
    if avg_val is not None and vmax > 0:
        ay = bot - (avg_val / vmax) * (bot - top)
        els.append('<line x1="0" y1="%.1f" x2="%d" y2="%.1f" stroke="#8A6A00" stroke-width="1" '
                   'stroke-dasharray="3 2" opacity="0.75"/>' % (ay, W, ay))
    for i, (dt, v_s, cnt_s) in enumerate(pts):
        v = float(v_s)
        bh = max(3.0, (v / vmax) * (bot - top))
        x = i * bar_span + (bar_span - bar_w) / 2.0
        y = bot - bh
        is_last = i == n - 1
        is_above = avg_val is not None and v > avg_val
        fill = "#1B3A5C" if is_last else ("#B07A1E" if is_above else "#C9C2B6")
        op = ' opacity="0.72"' if (not is_last and is_above) else ""
        els.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="1" fill="%s"%s>'
                   '<title>%s: %s%s</title></rect>'
                   % (x, y, bar_w, bh, fill, op, _html_mod.escape(dt), _html_mod.escape(v_s),
                      (" (" + _html_mod.escape(cnt_s) + ")") if cnt_s else ""))
        fw = ' font-weight="600" fill="#1B3A5C"' if is_last else ' fill="#6E767F"'
        els.append('<text x="%.1f" y="44" text-anchor="middle" font-size="9"%s>%s</text>'
                   % (x + bar_w / 2.0, fw, _html_mod.escape(dt)))
    els.append("</svg>")
    return "".join(els)


def _build_limitup_visual(zt_text, hhi_text, hit_text, fallback_chips=""):
    chips_html = ""
    if zt_text:
        m_top3 = re.search(r"前三\s*([^；;。]+?)(?:[（(]([^）)]+)[）)])?[；;。]", zt_text)
        m_pool = re.search(r"涨停\s*(\d+\s*家(?:\s*[（(][^）)]+[）)])?)", zt_text)
        if m_top3:
            c_list = []
            for s in [x.strip() for x in re.split(r"[/／、]", m_top3.group(1)) if x.strip()]:
                mm = re.match(r"^([^\d\s]+)\s*(\d+)$", s)
                if mm:
                    c_list.append('<span class="rv-psix-chip">%s <em>%s 家</em></span>'
                                  % (_html_mod.escape(mm.group(1)), mm.group(2)))
                else:
                    c_list.append('<span class="rv-psix-chip">%s</span>' % _html_mod.escape(s))
            sum_bits = [b for b in (m_top3.group(2).strip() if m_top3.group(2) else "",
                                    ("总 " + m_pool.group(1).strip()) if m_pool else "") if b]
            if sum_bits:
                c_list.append('<span class="rv-psix-chip" style="color:var(--ink-3)">%s</span>'
                              % _html_mod.escape(" · ".join(sum_bits)))
            chips_html = '<div class="rv-psix-chips">%s</div>' % "".join(c_list)
    if not chips_html and fallback_chips:
        chips_html = '<div class="rv-psix-chips">%s</div>' % fallback_chips

    m_avg = re.search(r"5\s*日均\s*(\d+\.\d+)", (zt_text or "") + " " + (hit_text or ""))
    avg_val = float(m_avg.group(1)) if m_avg else None
    svg_html = _build_hhi_svg(hhi_text, avg_val)

    tier_html, tier_txt = "", ""
    if zt_text:
        tiers = re.findall(r"(首板|\d+\s*板)\s*(\d+)\s*家(?:\s*[（(]([^）)]+)[）)])?", zt_text)
        if tiers:
            tot = sum(int(n) for _, n, _ in tiers) or 1
            colors = ("#C9C2B6", "#B07A1E", "#C0392B", "#14181D", "#1B3A5C")
            bars = "".join(
                '<span style="width:%.2f%%;background:%s" title="%s %s 家%s"></span>'
                % (max(1.2, int(n) / float(tot) * 100.0), colors[min(i, len(colors) - 1)],
                   _html_mod.escape(lb), n, ("（" + _html_mod.escape(pct) + "）") if pct else "")
                for i, (lb, n, pct) in enumerate(tiers)
            )
            tier_txt = " · ".join("%s %s%s" % (lb.replace(" ", ""), n, ("（%s）" % pct.strip()) if pct else "")
                                  for lb, n, pct in tiers)
            tier_html = '<div class="rv-psix-tier">%s</div>' % bars

    meta_lines = []
    if avg_val is not None:
        m_cmp = re.search(r"(低于均值[^。]*|高于均值[^。]*)", zt_text) if zt_text else None
        cmp_note = (" · " + m_cmp.group(1).strip()) if m_cmp else ""
        meta_lines.append('<div>5 日均 <b style="color:var(--gold)">%.4f</b>%s%s</div>'
                          % (avg_val, "（虚线）" if svg_html else "", _html_mod.escape(cmp_note)))
    if tier_txt:
        meta_lines.append("<div>%s</div>" % _html_mod.escape(tier_txt))
    if tier_html:
        meta_lines.append(tier_html)

    hhi_block = ""
    if svg_html or meta_lines:
        hhi_block = '<div class="rv-psix-hhi">%s<div class="rv-psix-hhi-meta">%s</div></div>' % (svg_html, "".join(meta_lines))
    return chips_html + hhi_block


def _transform_appendix_six(html):
    sec_re = re.compile(r'<section class="sec[^"]*">[\s\S]*?</section>')

    def _sec_repl(sm):
        sec = sm.group(0)
        mh = re.search(r'<h2 class="sec-h">[\s\S]*?</h2>', sec)
        if not mh or "六格" not in _plain_text(mh.group(0)):
            return sec
        body_start, body_end = mh.end(), sec.rfind("</section>")
        if body_end <= body_start:
            return sec
        body = sec[body_start:body_end]
        m_sum = re.search(r'<div class="table-wrapper"><table>[\s\S]*?</table></div>', body)
        parsed_sum = _parse_html_table(m_sum.group(0)) if m_sum else None
        if not parsed_sum:
            return sec
        sum_ths, sum_rows, _ = parsed_sum
        if len(sum_ths) < 3 or sum_ths[0] != "格" or not (4 <= len(sum_rows) <= 6):
            return sec
        if not any("判据" in h for h in sum_ths) or not any("命中" in h for h in sum_ths):
            return sec

        crit_i = next(i for i, h in enumerate(sum_ths) if "判据" in h)
        hit_i = next(i for i, h in enumerate(sum_ths) if "命中" in h)
        sort_i = next((i for i, h in enumerate(sum_ths) if "排序" in h), None)

        cells, cell_by_name = [], {}
        for idx, r in enumerate(sum_rows):
            nm = r[0]
            no, tone_cls, _ = _SIX_META.get(nm, ("0%d" % (idx + 1), "c-blue", "d5"))
            item = {
                "no": no, "tone": tone_cls, "name": nm, "criteria": r[crit_i],
                "hit": r[hit_i], "sort": r[sort_i] if (sort_i is not None and sort_i < len(r)) else "",
                "cap": "", "tbl_html": "", "ths": [], "rows_plain": [],
            }
            cells.append(item)
            cell_by_name[nm] = item

        rest, consumed_spans = body[m_sum.end():], []
        sub_pat = re.compile(r"<p>\s*<strong>([^<]+)</strong>\s*</p>\s*(<div class=\"table-wrapper\"><table>[\s\S]*?</table></div>)")
        for mm in sub_pat.finditer(rest):
            cap = _plain_text(mm.group(1))
            matched_name = next((nm for nm in cell_by_name if cap.startswith(nm)), None)
            parsed = _parse_html_table(mm.group(2)) if matched_name else None
            if not parsed:
                continue
            c = cell_by_name[matched_name]
            c["cap"], (c["ths"], c["rows_plain"], _) = cap, parsed
            c["tbl_html"] = _colorize_six_table_cells(mm.group(2))
            consumed_spans.append((mm.start(), mm.end()))

        if not consumed_spans:
            m_all = re.search(
                r"(?:<p>\s*<strong>[^<]*明细[^<]*</strong>\s*</p>\s*)?(<div class=\"table-wrapper\"><table>[\s\S]*?</table></div>)",
                rest,
            )
            parsed = _parse_html_table(m_all.group(1)) if m_all else None
            if parsed and parsed[0] and parsed[0][0] == "格" and len(parsed[0]) >= 3:
                all_ths, all_plain, all_raw = parsed
                sub_ths, cur_g = all_ths[1:], None
                grouped = {nm: ([], []) for nm in cell_by_name}
                for rp, rrow in zip(all_plain, all_raw):
                    cur_g = rp[0].strip() or cur_g
                    if cur_g in grouped and rp[1].strip() not in ("今日无", "无", "—"):
                        grouped[cur_g][0].append(rp[1:])
                        grouped[cur_g][1].append(rrow[1:])
                if any(v[0] for v in grouped.values()):
                    for nm, (rpl, rrw) in grouped.items():
                        if rpl:
                            c = cell_by_name[nm]
                            c["ths"], c["rows_plain"], c["tbl_html"] = sub_ths, rpl, _build_sub_table(sub_ths, rrw)
                    consumed_spans.append((m_all.start(), m_all.end()))

        zt_text, hhi_text = "", ""
        if "涨停集中" in cell_by_name:
            for m_p in re.finditer(r"<p>[\s\S]*?</p>", rest):
                if any(a <= m_p.start() and m_p.end() <= b for a, b in consumed_spans):
                    continue
                pt = _plain_text(m_p.group(0))
                if pt.startswith(("涨停集中：", "涨停集中:")):
                    zt_text = pt
                    consumed_spans.append((m_p.start(), m_p.end()))
                elif pt.startswith(("HHI 近 5 日", "HHI近5日")):
                    hhi_text = pt
                    consumed_spans.append((m_p.start(), m_p.end()))

        consumed_spans.sort()
        # 吞并 0 命中或无表的孤儿格标题行（如 <p><strong>冷门背离（0）</strong></p>）
        for m_p in re.finditer(r"<p>\s*<strong>([^<]+)</strong>([\s\S]*?)</p>", rest):
            if any(a <= m_p.start() and m_p.end() <= b for a, b in consumed_spans):
                continue
            cap_p = _plain_text(m_p.group(1))
            if any(cap_p.startswith(nm) for nm in cell_by_name):
                consumed_spans.append((m_p.start(), m_p.end()))
        consumed_spans.sort()
        tail_parts, cur = [], 0
        for a, b in consumed_spans:
            if a > cur:
                tail_parts.append(rest[cur:a])
            cur = max(cur, b)
        tail_parts.append(rest[cur:])
        leftover = "".join(tail_parts).strip()

        card_htmls = [_render_six_card(c, zt_text, hhi_text) for c in cells]
        grid_html = '<div class="rv-psix"><div class="rv-psix-grid">%s</div></div>' % "".join(card_htmls)
        return sec[:body_start] + body[:m_sum.start()] + grid_html + ("\n" + leftover if leftover else "") + sec[body_end:]

    return sec_re.sub(_sec_repl, html)


def _render_six_card(c, zt_text, hhi_text):
    nm, raw_hit = c["name"], c["hit"].strip()
    if nm == "涨停集中":
        m_h = re.match(r"(\d+\.\d+)", raw_hit) or re.search(r"HHI\s*(\d+\.\d+)", zt_text or "")
        hit_disp = ("HHI " + m_h.group(1)) if m_h else raw_hit
        fb = _build_six_chips(nm, c["ths"], c["rows_plain"]) if c["rows_plain"] else ""
        mid = _build_limitup_visual(zt_text, hhi_text, c["hit"], fallback_chips=fb) or (
            '<div class="rv-psix-empty">%s</div>' % _html_mod.escape(c["hit"])
        )
    else:
        if re.fullmatch(r"\d+", raw_hit):
            m_cnt = re.search(r"[（(]([^）)]+)[）)]", c["cap"]) if c["cap"] else None
            cap_extra = m_cnt.group(1).strip() if (m_cnt and not m_cnt.group(1).strip().isdigit()) else ""
            hit_disp = cap_extra or ("0 命中" if raw_hit == "0" else ("命中 " + raw_hit))
        else:
            hit_disp = ("命中 " + raw_hit) if re.match(r"^\d+\s*[（(]", raw_hit) else raw_hit
        chips = _build_six_chips(nm, c["ths"], c["rows_plain"])
        if chips:
            mid = '<div class="rv-psix-chips">%s</div>' % chips
        elif re.match(r"^0(?:\D|$)", raw_hit):
            mid = ""
        else:
            mid = '<div class="rv-psix-empty">命中 %s（详见下方图/说明）</div>' % _html_mod.escape(raw_hit)

    rule_parts = ["判据：" + c["criteria"]]
    if c["sort"] and c["sort"] != "—":
        rule_parts.append("排序：" + c["sort"])
    if nm == "涨停集中" and hhi_text:
        rule_parts.append(hhi_text)
    rule_html = '<div class="rv-psix-rule">%s</div>' % _html_mod.escape(" · ".join(rule_parts))

    det_html = ""
    if c["tbl_html"]:
        det_html = '<details class="rv-psix-det"><summary>展开明细（%d 行）</summary>%s</details>' % (len(c["rows_plain"]), c["tbl_html"])
    elif nm == "涨停集中" and zt_text:
        det_html = ('<details class="rv-psix-det"><summary>展开原始说明</summary>'
                    '<p style="margin:6px 0 0;font-size:12px;color:var(--ink-2)">%s</p></details>' % _html_mod.escape(zt_text))

    return (
        '<article class="rv-psix-card %s"><div class="rv-psix-top"><span class="rv-psix-no">%s</span>'
        '<b>%s</b><span class="rv-psix-cnt">%s</span></div>%s%s%s</article>'
        % (c["tone"], _html_mod.escape(c["no"]), _html_mod.escape(nm),
           _html_mod.escape(hit_disp), mid, rule_html, det_html)
    )
