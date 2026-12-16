# -*- coding: utf-8 -*-
"""review 纸面附录 A 六格判据与 HHI 柱图卡片变换。"""
from __future__ import annotations

import html as _html_mod
import re

from app.shared.plugin_kit import load_sibling_module

_T = load_sibling_module(__file__, __package__ or "", "review", "paper_tables")
_plain_text, _parse_float, _signed_cls, _add_tag_cls, _parse_html_table = (
    _T._plain_text, _T._parse_float, _T._signed_cls, _T._add_tag_cls, _T._parse_html_table,
)
_SIX_META = {
    "持续吸金": ("01", "c-up", "d5"), "冷门背离": ("02", "c-blue", "d5"), "冷门流入": ("02", "c-blue", "d5"),
    "强共振": ("03", "c-up", "limitup"), "共振流出": ("04", "c-dn", "d1"), "杠杆背离": ("05", "c-warn", "div"),
    "涨停集中": ("06", "c-warn", "hhi"),
}
_norm_six_col = lambda h: re.sub(r"\s*[（(][^）)]*[）)]\s*$", "", (h or "").strip()).strip().lower()


def _colorize_six_table_cells(table_html):
    hm, bm = re.search(r"<thead[^>]*>([\s\S]*?)</thead>", table_html), re.search(r"<tbody[^>]*>([\s\S]*?)</tbody>", table_html)
    ths = [_norm_six_col(_plain_text(x)) for x in re.findall(r"<th(?=[\s>])[\s\S]*?</th>", hm.group(1))] if (hm and bm) else []
    signed_cols = {i for i, h in enumerate(ths) if h in ("pct", "d1", "d5")}
    if not signed_cols:
        return table_html
    def _row_sub(rm):
        idx = [0]
        def _td_sub(tm):
            i, idx[0], cell = idx[0], idx[0] + 1, tm.group(0)
            return (_add_tag_cls(cell, "td", cls) if (i in signed_cols and "pct--" not in cell and (cls := _signed_cls(_parse_float(_plain_text(cell))))) else cell)
        return re.sub(r"<td(?=[\s>])[\s\S]*?</td>", _td_sub, rm.group(0))
    return table_html[:bm.start(1)] + re.sub(r"<tr(?=[\s>])[\s\S]*?</tr>", _row_sub, bm.group(1)) + table_html[bm.end(1):]


def _build_sub_table(ths, rows_raw):
    head = "".join(f"<th>{_html_mod.escape(h)}</th>" for h in ths)
    body = "\n".join("<tr>" + "".join(tds) + "</tr>" for tds in rows_raw)
    return _colorize_six_table_cells(f'<div class="table-wrapper"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')


def _build_six_chips(cell_name, ths, rows_plain):
    if not rows_plain:
        return ""
    idx_map = {_norm_six_col(h): i for i, h in enumerate(ths)}
    bi, pi, d1i, d5i = idx_map.get("板块", 0), idx_map.get("pct"), idx_map.get("d1"), idx_map.get("d5")
    si, zti = idx_map.get("state", idx_map.get("结构")), idx_map.get("涨停", idx_map.get("涨停家数"))
    mode = _SIX_META.get(cell_name, ("", "", "d5"))[2]
    em = lambda txt, pfx="", suf="": (f'<em{f" class=\"{c}\"" if (c := _signed_cls(_parse_float(txt))) else ""}>'
                                      f'{_html_mod.escape(pfx)}{_html_mod.escape(txt)}{_html_mod.escape(suf)}</em>') if (txt and txt != "—") else ""
    chips = []
    for r in rows_plain[:6]:
        if not (nm := r[bi] if bi < len(r) else "") or nm in ("今日无", "无", "—"):
            continue
        get = lambda i: r[i] if (i is not None and i < len(r)) else ""
        pct_s, d1_s, d5_s, st_s, zt_s = get(pi), get(d1i), get(d5i), get(si), get(zti)
        parts = [_html_mod.escape(nm)]
        if mode in ("d5", "d1"):
            parts.append(em(d5_s if mode == "d5" else d1_s, f"{mode} "))
        elif mode == "hhi":
            parts.append(f"<em>{_html_mod.escape(zt_s)} 家</em>" if (zt_s and zt_s != "—") else "")
        elif mode in ("limitup", "div"):
            parts.append(em(pct_s, "", "%" if "%" not in pct_s else ""))
            if mode == "limitup":
                parts.extend([f"<em>{_html_mod.escape(zt_s)} 家</em>" if (zt_s and zt_s != "—") else "",
                              '<span class="st">未转多</span>' if (st_s and st_s != "多") else ""])
            else:
                parts.append(em(d1_s, "d1 "))
        else:
            parts.append(em(d1_s or d5_s))
        chips.append(f'<span class="rv-psix-chip">{" ".join(p for p in parts if p)}</span>')
    return "".join(chips)


def _build_hhi_svg(hhi_text, avg_val):
    pts = re.findall(r"(\d{1,2}-\d{1,2})\s+(\d+\.\d+)(?:\s*[（(]([^）)]+)[）)])?", hhi_text or "")
    if len(pts) < 3:
        return ""
    vmax = max([float(v) for _, v, _ in pts] + ([avg_val] if avg_val is not None else []) + [0.02]) * 1.15
    n, W, H, top, bot = len(pts), 216, 46, 4, 34
    bar_span, bar_w = W / float(n), max(14.0, min(26.0, W / float(n) * 0.62))
    els = [f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="HHI 近5日走势"><title>HHI 近 {n} 日走势</title><desc>各日涨停集中度 HHI 柱图及均值虚线</desc>']
    if avg_val is not None and vmax > 0:
        ay = bot - (avg_val / vmax) * (bot - top)
        els.append(f'<line x1="0" y1="{ay:.1f}" x2="{W}" y2="{ay:.1f}" stroke="#8A6A00" stroke-width="1" stroke-dasharray="3 2" opacity="0.75"/>')
    for i, (dt, v_s, cnt_s) in enumerate(pts):
        v, is_last = float(v_s), i == n - 1
        bh = max(3.0, (v / vmax) * (bot - top))
        x, y, is_above = i * bar_span + (bar_span - bar_w) / 2.0, bot - bh, avg_val is not None and v > avg_val
        fill = "#1B3A5C" if is_last else ("#B07A1E" if is_above else "#C9C2B6")
        els.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="1" fill="{fill}"{" opacity=\"0.72\"" if (not is_last and is_above) else ""}><title>{_html_mod.escape(dt)}: {_html_mod.escape(v_s)}{f" ({_html_mod.escape(cnt_s)})" if cnt_s else ""}</title></rect>')
        els.append(f'<text x="{x + bar_w / 2.0:.1f}" y="44" text-anchor="middle" font-size="9"{" font-weight=\"600\" fill=\"#1B3A5C\"" if is_last else " fill=\"#6E767F\""}>{_html_mod.escape(dt)}</text>')
    return "".join(els) + "</svg>"


def _build_limitup_visual(zt_text, hhi_text, hit_text, fallback_chips=""):
    chips_html = ""
    if zt_text and (m_top3 := re.search(r"前三\s*([^；;。]+?)(?:[（(]([^）)]+)[）)])?[；;。]", zt_text)):
        m_pool = re.search(r"涨停\s*(\d+\s*家(?:\s*[（(][^）)]+[）)])?)", zt_text)
        c_list = [
            f'<span class="rv-psix-chip">{_html_mod.escape(mm.group(1))} <em>{mm.group(2)} 家</em></span>'
            if (mm := re.match(r"^([^\d\s]+)\s*(\d+)$", s)) else f'<span class="rv-psix-chip">{_html_mod.escape(s)}</span>'
            for s in (x.strip() for x in re.split(r"[/／、]", m_top3.group(1)) if x.strip())
        ]
        if sum_bits := [b for b in (m_top3.group(2).strip() if m_top3.group(2) else "", f"总 {m_pool.group(1).strip()}" if m_pool else "") if b]:
            c_list.append(f'<span class="rv-psix-chip" style="color:var(--ink-3)">{_html_mod.escape(" · ".join(sum_bits))}</span>')
        chips_html = f'<div class="rv-psix-chips">{"".join(c_list)}</div>'
    elif fallback_chips:
        chips_html = f'<div class="rv-psix-chips">{fallback_chips}</div>'

    m_avg = re.search(r"5\s*日均\s*(\d+\.\d+)", (zt_text or "") + " " + (hit_text or ""))
    avg_val = float(m_avg.group(1)) if m_avg else None
    svg_html, meta_lines = _build_hhi_svg(hhi_text, avg_val), []
    if avg_val is not None:
        m_cmp = re.search(r"(低于均值[^。]*|高于均值[^。]*)", zt_text) if zt_text else None
        meta_lines.append(f'<div>5 日均 <b style="color:var(--gold)">{avg_val:.4f}</b>{"（虚线）" if svg_html else ""}{_html_mod.escape(f" · {m_cmp.group(1).strip()}" if m_cmp else "")}</div>')
    if zt_text and (tiers := re.findall(r"(首板|\d+\s*板)\s*(\d+)\s*家(?:\s*[（(]([^）)]+)[）)])?", zt_text)):
        tot, colors = sum(int(n) for _, n, _ in tiers) or 1, ("#C9C2B6", "#B07A1E", "#C0392B", "#14181D", "#1B3A5C")
        bars = "".join(f'<span style="width:{max(1.2, int(n) / float(tot) * 100.0):.2f}%;background:{colors[min(i, 4)]}" title="{_html_mod.escape(lb)} {n} 家{f"（{_html_mod.escape(pct)}）" if pct else ""}"></span>'
                       for i, (lb, n, pct) in enumerate(tiers))
        tier_txt = " · ".join(f"{lb.replace(' ', '')} {n}{f'（{pct.strip()}）' if pct else ''}" for lb, n, pct in tiers)
        meta_lines.extend([f"<div>{_html_mod.escape(tier_txt)}</div>", f'<div class="rv-psix-tier">{bars}</div>'])
    return chips_html + (f'<div class="rv-psix-hhi">{svg_html}<div class="rv-psix-hhi-meta">{"".join(meta_lines)}</div></div>' if (svg_html or meta_lines) else "")


def _transform_appendix_six(html):
    def _sec_repl(sm):
        sec = sm.group(0)
        mh = re.search(r'<h2 class="sec-h">[\s\S]*?</h2>', sec)
        if not mh or "六格" not in _plain_text(mh.group(0)) or (body_end := sec.rfind("</section>")) <= (body_start := mh.end()):
            return sec
        body = sec[body_start:body_end]
        m_sum = re.search(r'<div class="table-wrapper"><table>[\s\S]*?</table></div>', body)
        if not (parsed_sum := _parse_html_table(m_sum.group(0)) if m_sum else None):
            return sec
        sum_ths, sum_rows, _ = parsed_sum
        if len(sum_ths) < 3 or sum_ths[0] != "格" or not (4 <= len(sum_rows) <= 6) or not any("判据" in h for h in sum_ths) or not any("命中" in h for h in sum_ths):
            return sec

        crit_i, hit_i = next(i for i, h in enumerate(sum_ths) if "判据" in h), next(i for i, h in enumerate(sum_ths) if "命中" in h)
        sort_i = next((i for i, h in enumerate(sum_ths) if "排序" in h), None)
        cells = [
            {"no": (meta := _SIX_META.get(r[0], (f"0{idx + 1}", "c-blue", "d5")))[0], "tone": meta[1], "name": r[0],
             "criteria": r[crit_i], "hit": r[hit_i], "sort": r[sort_i] if (sort_i is not None and sort_i < len(r)) else "",
             "cap": "", "tbl_html": "", "ths": [], "rows_plain": []}
            for idx, r in enumerate(sum_rows)
        ]
        cell_by_name, rest, consumed = {c["name"]: c for c in cells}, body[m_sum.end():], []
        for mm in re.finditer(r"<p>\s*<strong>([^<]+)</strong>\s*</p>\s*(<div class=\"table-wrapper\"><table>[\s\S]*?</table></div>)", rest):
            cap = _plain_text(mm.group(1))
            if (matched := next((nm for nm in cell_by_name if cap.startswith(nm)), None)) and (parsed := _parse_html_table(mm.group(2))):
                c = cell_by_name[matched]
                c["cap"], (c["ths"], c["rows_plain"], _), c["tbl_html"] = cap, parsed, _colorize_six_table_cells(mm.group(2))
                consumed.append((mm.start(), mm.end()))
        if not consumed:
            m_all = re.search(r"(?:<p>\s*<strong>[^<]*明细[^<]*</strong>\s*</p>\s*)?(<div class=\"table-wrapper\"><table>[\s\S]*?</table></div>)", rest)
            if (parsed := _parse_html_table(m_all.group(1)) if m_all else None) and parsed[0] and parsed[0][0] == "格" and len(parsed[0]) >= 3:
                sub_ths, cur_g, grouped = parsed[0][1:], None, {nm: ([], []) for nm in cell_by_name}
                for rp, rrow in zip(parsed[1], parsed[2]):
                    cur_g = rp[0].strip() or cur_g
                    if cur_g in grouped and rp[1].strip() not in ("今日无", "无", "—"):
                        grouped[cur_g][0].append(rp[1:])
                        grouped[cur_g][1].append(rrow[1:])
                if any(v[0] for v in grouped.values()):
                    for nm, (rpl, rrw) in grouped.items():
                        if rpl:
                            c = cell_by_name[nm]
                            c["ths"], c["rows_plain"], c["tbl_html"] = sub_ths, rpl, _build_sub_table(sub_ths, rrw)
                    consumed.append((m_all.start(), m_all.end()))
        zt_text, hhi_text = "", ""
        in_cons = lambda m: any(a <= m.start() and m.end() <= b for a, b in consumed)
        for m_p in (re.finditer(r"<p>[\s\S]*?</p>", rest) if "涨停集中" in cell_by_name else ()):
            if not in_cons(m_p):
                pt = _plain_text(m_p.group(0))
                if pt.startswith(("涨停集中：", "涨停集中:")):
                    zt_text = pt; consumed.append((m_p.start(), m_p.end()))
                elif pt.startswith(("HHI 近 5 日", "HHI近5日")):
                    hhi_text = pt; consumed.append((m_p.start(), m_p.end()))
        consumed.extend((m_p.start(), m_p.end()) for m_p in re.finditer(r"<p>\s*<strong>([^<]+)</strong>([\s\S]*?)</p>", rest)
                        if not in_cons(m_p) and any(_plain_text(m_p.group(1)).startswith(nm) for nm in cell_by_name))
        tail_parts, cur = [], 0
        for a, b in sorted(consumed):
            if a > cur:
                tail_parts.append(rest[cur:a])
            cur = max(cur, b)
        leftover = "".join(tail_parts + [rest[cur:]]).strip()
        grid_html = f'<div class="rv-psix"><div class="rv-psix-grid">{"".join(_render_six_card(c, zt_text, hhi_text) for c in cells)}</div></div>'
        return sec[:body_start] + body[:m_sum.start()] + grid_html + (f"\n{leftover}" if leftover else "") + sec[body_end:]
    return re.sub(r'<section class="sec[^"]*">[\s\S]*?</section>', _sec_repl, html)


def _render_six_card(c, zt_text, hhi_text):
    nm, raw_hit = c["name"], c["hit"].strip()
    if nm == "涨停集中":
        m_h = re.match(r"(\d+\.\d+)", raw_hit) or re.search(r"HHI\s*(\d+\.\d+)", zt_text or "")
        hit_disp = f"HHI {m_h.group(1)}" if m_h else raw_hit
        mid = _build_limitup_visual(zt_text, hhi_text, c["hit"], fallback_chips=_build_six_chips(nm, c["ths"], c["rows_plain"]) if c["rows_plain"] else "") or f'<div class="rv-psix-empty">{_html_mod.escape(c["hit"])}</div>'
    else:
        if re.fullmatch(r"\d+", raw_hit):
            m_cnt = re.search(r"[（(]([^）)]+)[）)]", c["cap"]) if c["cap"] else None
            cap_extra = m_cnt.group(1).strip() if (m_cnt and not m_cnt.group(1).strip().isdigit()) else ""
            hit_disp = cap_extra or ("0 命中" if raw_hit == "0" else f"命中 {raw_hit}")
        else:
            hit_disp = f"命中 {raw_hit}" if re.match(r"^\d+\s*[（(]", raw_hit) else raw_hit
        chips = _build_six_chips(nm, c["ths"], c["rows_plain"])
        mid = f'<div class="rv-psix-chips">{chips}</div>' if chips else ("" if re.match(r"^0(?:\D|$)", raw_hit) else f'<div class="rv-psix-empty">命中 {_html_mod.escape(raw_hit)}（详见下方图/说明）</div>')

    rule_parts = [f"判据：{c['criteria']}"] + ([f"排序：{c['sort']}"] if (c["sort"] and c["sort"] != "—") else []) + ([hhi_text] if (nm == "涨停集中" and hhi_text) else [])
    det_html = (f'<details class="rv-psix-det"><summary>展开明细（{len(c["rows_plain"])} 行）</summary>{c["tbl_html"]}</details>' if c["tbl_html"] else
                (f'<details class="rv-psix-det"><summary>展开原始说明</summary><p style="margin:6px 0 0;font-size:12px;color:var(--ink-2)">{_html_mod.escape(zt_text)}</p></details>' if (nm == "涨停集中" and zt_text) else ""))
    return f'<article class="rv-psix-card {c["tone"]}"><div class="rv-psix-top"><span class="rv-psix-no">{_html_mod.escape(c["no"])}</span><b>{_html_mod.escape(nm)}</b><span class="rv-psix-cnt">{_html_mod.escape(hit_disp)}</span></div>{mid}<div class="rv-psix-rule">{_html_mod.escape(" · ".join(rule_parts))}</div>{det_html}</article>'
