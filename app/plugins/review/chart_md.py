# -*- coding: utf-8 -*-
"""review 图表模板 Markdown 抽取与分节解析器。"""
from __future__ import annotations

import json
import os
import re
from typing import Any

_QUOTE_PREFIXES = ("我的判断：", "我的判断:", "判断：", "判断:", "一句话归因：", "一句话归因:")


def _rnd(v, n=2):
    return None if v is None else round(float(v), n)


def _num(v):
    if v is None:
        return None
    try:
        return float(str(v).replace(",", "").replace("−", "-").strip())
    except (TypeError, ValueError):
        return None


def _strip_marks(s):
    if not s:
        return ""
    s = re.sub(r"\{[rgyx]\}", "", str(s))
    return s.replace("**", "").replace("`", "").strip()


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _th(v, n=2):
    return "—" if v is None else f"{float(v):,.{n}f}"


def _sg(v, n=2, unit=""):
    if v is None:
        return "—"
    v = float(v)
    sign = "+" if v > 0 else ("−" if v < 0 else "")
    return f"{sign}{abs(v):.{n}f}{unit}"


def _sg_th(v, n=2):
    if v is None:
        return "—"
    v = float(v)
    sign = "+" if v > 0 else ("−" if v < 0 else "")
    return f"{sign}{abs(v):,.{n}f}"


def _int(v):
    return "—" if v is None else str(int(round(float(v))))


def _md_short(d):
    m = re.match(r"^(?:\d{4}-)?(\d{1,2})-(\d{1,2})$", str(d or ""))
    return f"{int(m.group(1))}/{int(m.group(2))}" if m else str(d or "—")


def _find_line(md, prefix):
    for ln in md.split("\n"):
        if ln.startswith(prefix):
            return ln
    return None


def _after_colon(line, key=None):
    if not line or (key and key not in line):
        return None
    i = line.find("：")
    return _strip_marks(line[i + 1:]) if i >= 0 else None


def _section(md, start_pat, end_pat):
    m = re.search(start_pat, md, re.M)
    if not m:
        return ""
    s = m.end()
    e = re.search(end_pat, md[s:], re.M)
    return md[s:s + e.start()] if e else md[s:]


def _table_rows(block):
    rows = []
    for ln in block.split("\n"):
        t = ln.strip()
        if not t.startswith("|") or not t.endswith("|"):
            continue
        cells = [c.strip() for c in t.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c or "") for c in cells if c is not None):
            continue
        if any(c for c in cells):
            rows.append([_strip_marks(c) for c in cells])
    return rows


def _bullets(block):
    return [_strip_marks(t[2:]) for ln in block.split("\n")
            if (t := ln.strip()).startswith("- ") and not t.startswith("- [")]


def _quotes_by_section(md):
    lines = md.split("\n")
    heads, subs = [], []
    for i, ln in enumerate(lines):
        m = re.match(r"^##\s+(.+?)\s*$", ln)
        if m:
            t = _strip_marks(m.group(1))
            m2 = re.match(r"^([〇一二三四五六七八九十]+)、\s*(.+)$", t)
            heads.append((i, m2.group(1), m2.group(2)) if m2 else (i, "", t))
        elif (m := re.match(r"^###\s+(.+?)\s*$", ln)):
            subs.append((i, _strip_marks(m.group(1))))

    def _last_head(i):
        no, ti, idx = "", "", -1
        for j, n2, t2 in heads:
            if j >= i:
                break
            no, ti, idx = n2, t2, j
        return no, ti, idx

    def _last_sub(i, head_idx):
        s = ""
        for idx, t2 in subs:
            if idx >= i:
                break
            if idx > head_idx:
                s = t2
        return s

    out = []
    for i, ln in enumerate(lines):
        if not ln.lstrip().startswith("> 💡"):
            continue
        head = _strip_marks(ln.lstrip()[1:].strip()).lstrip("💡").strip()
        kind = "我的判断"
        for p in _QUOTE_PREFIXES:
            if head.startswith(p):
                kind, head = p.rstrip(":："), head[len(p):]
                break
        buf = [head.strip()] if head.strip() else []
        j = i + 1
        while j < len(lines) and lines[j].startswith(">"):
            body = _strip_marks(lines[j][1:].strip())
            if body.startswith("💡"):
                break
            if not body:
                if buf and buf[-1] != "":
                    buf.append("")
            elif buf and buf[-1] == "":
                buf.append(body)
            elif buf:
                buf[-1] += body
            else:
                buf.append(body)
            j += 1
        paras = [p for p in buf if p]
        if not paras:
            continue
        no, ti, hidx = _last_head(i)
        out.append({"key": "", "s_no": no or "附录", "s_title": ti,
                    "sub": _last_sub(i, hidx), "kind": kind,
                    "text": paras[0], "full": " ".join(paras)})

    k = k2 = 0
    for q in out:
        if q["kind"] == "我的判断":
            q["key"], q["primary"] = f"s{k}", True
            k += 1
        else:
            q["key"], q["primary"] = f"n{k2}", False
            k2 += 1
    return out


def _parse_questions(md):
    sec = _section(md, r"^## [^\n]*三问", r"^## ")
    return [{"n": int(r[0]), "q": r[1], "a": r[2], "ev": r[3],
             "ledger": r[4] if len(r) > 4 else ""}
            for r in _table_rows(sec) if len(r) >= 4 and re.fullmatch(r"\d+", (r[0] or "").strip())]


def _parse_gate_factors(s0):
    rows, final = [], {}
    for r in _table_rows(_section(s0, r"### 0\.1", r"### 0\.2")):
        if len(r) < 3 or (r[0] or "").strip() == "因子":
            continue
        k, v, fix = (r[0] or "").strip(), r[1], r[2]
        if k == "最终":
            raw = fix or ""
            mp = re.search(r"([\d.]+)\s*%", raw)
            ma = re.search(r"([\d,]+\.?\d*)\s*元", raw)
            final = {"pct": _num(mp.group(1)) if mp else None,
                     "amount": _num(ma.group(1)) if ma else None, "raw": raw}
            continue
        rows.append({"k": k, "v": v, "fix": fix or "—"})
    return rows, final


def _parse_scenarios(md):
    sec = _section(md, r"^## [^\n]*情景", r"^## ")
    return [{"id": r[0], "trigger": r[1], "prob": r[2],
             "prob_pct": _num(str(r[2]).replace("%", "")),
             "action": r[3], "layer_cn": "情景"}
            for r in _table_rows(sec) if len(r) >= 4 and "%" in (r[2] or "")]


def _parse_policy_chain(md):
    sec = _section(md, r"^## [^\n]*消息面", r"^## ")
    rows, cur = [], None
    for ln in sec.split("\n"):
        t = ln.strip()
        if t.startswith("- ") and "受益链" in t:
            head, _, rest = _strip_marks(t[2:]).strip().partition("→")
            benefit, hurt = rest.strip(), ""
            mm = re.search(r"受损链[：:]\s*(.+)$", rest)
            if mm:
                hurt, benefit = mm.group(1).strip(), rest[:mm.start()].strip()
            benefit = re.sub(r"^受益链[：:]\s*", "", benefit).strip()
            cur = {"t": head.strip(), "m": ("受益：" + benefit if benefit else "")
                   + ("｜受损：" + hurt if hurt else ""),
                   "v": "", "tone": "neutral", "src": "md:§三"}
            rows.append(cur)
        elif t.startswith("→") and cur is not None and not cur.get("v") and "资金" in t:
            body = re.sub(r"^资金验证[：:]\s*", "", _strip_marks(t[1:]).strip())
            cur["v"] = ("资金：" + body) if body else ""
            if any(k in body for k in ("没认账", "不认", "只有价", "情绪有", "微弱")):
                cur["tone"] = "warn"
            elif "认账" in body:
                cur["tone"] = "pos"
    return rows


def _parse_pos_table(s4):
    rows = []
    for r in _table_rows(s4):
        if len(r) < 8:
            continue
        mm = re.match(r"^(?:(.*?)\s*)?(\d{6})(?:\s+(.*))?$", (r[1] or "").strip())
        if not mm:
            continue
        name = (mm.group(1) or mm.group(3) or "").strip() or mm.group(2)
        note = r[7] or ""
        ma = re.search(r"最近档?\s*([A-Za-z_]+)\s*([\d.]+)\s*（([+\-−][\d.]+)%）", note)
        anchor_label, anchor = (ma.group(1), _num(ma.group(2))) if ma else ("无锚", None)
        rows.append({"book": r[0], "name": name, "code": mm.group(2),
                     "qty": _num(r[2]), "cost": _num(r[3]), "close": _num(r[4]),
                     "dist_pct": _num(str(r[5]).rstrip("%")) if r[5] not in ("", "—") else None,
                     "pct": _num(str(r[6]).rstrip("%")) if r[6] not in ("", "—") else None,
                     "anchor": anchor, "anchor_label": anchor_label, "note": note})
    return rows


def _parse_manual_summary(s4):
    for ln in s4.split("\n"):
        if "手工单合计" not in ln:
            continue
        t = _strip_marks(ln).lstrip("> ").strip()
        out = {"raw": t}
        if (mm := re.search(r"市值\s*([\d,]+)\s*元", t)):
            out["mv"] = _num(mm.group(1))
        if (mm := re.search(r"成本\s*([\d,]+\.?\d*)", t)):
            out["cost"] = _num(mm.group(1))
        if (mm := re.search(r"浮亏\s*([−\-]?[\d,]+)\s*元（([−\-]?[\d.]+)%）", t)):
            out["pl"], out["pl_pct"] = _num(mm.group(1)), _num(mm.group(2))
        return out
    return None


def _parse_md_market(md, out):
    s0 = _section(md, r"^## 〇、", r"^## 一、")
    mm = re.search(r"第 (\d+) 个交易日", s0)
    out["switch_days"] = int(mm.group(1)) if mm else None
    mm = re.search(r"温度较\s*([\d/]+)（(\d+)°C）\s*\*?\*?回升\s*(\d+)\s*度", s0)
    out["temp_prev"] = int(mm.group(2)) if mm else None
    out["temp_delta"] = int(mm.group(3)) if mm else None
    out["temp_prev_disp"] = mm.group(1) if mm else None
    out["temp_note"] = next(
        (_strip_marks(ln.strip().lstrip("- ").strip()) for ln in s0.split("\n")
         if ln.strip().startswith(("- 温度较", "- **温度较"))), None)
    out["temp_dims"] = [
        {"k": r[0], "v": r[1], "score": int(r[2])}
        for r in _table_rows(_section(s0, r"### 0\.2", r"### 0\.3"))
        if len(r) >= 3 and r[0] in ("估值", "量能", "趋势", "情绪") and re.fullmatch(r"\d+", r[2] or "")
    ]
    s03 = _section(s0, r"### 0\.3", r"### 0\.4")
    for r in _table_rows(s03):
        if r and r[0] == "全A" and len(r) >= 3:
            out["allA_close"], out["allA_pct"] = _num(r[1]), _num(r[2].rstrip("%"))
            break
    mm = re.search(r"10:00 的涨\s*(\d+)/跌\s*(\d+)", s03)
    out["intraday_1000"] = (int(mm.group(1)), int(mm.group(2))) if mm else None
    mm = re.search(r"11:30 全A\s*([−\-][\d.]+)%、科创50 盘中最低\s*([−\-][\d.]+)%、创业板\s*([−\-][\d.]+)%", s03)
    out["intraday_1130"] = tuple(_num(x) for x in mm.groups()) if mm else None
    mm = re.search(r"）\s*，(.+?)；", s03)
    out["intraday_tail"] = _strip_marks(mm.group(1)) if mm else None
    s04 = _section(s0, r"### 0\.4", r"^## 一、")
    mm = re.search(r"上方压力\s*([\d,]+)\s*/\s*([\d,]+)，下方支撑\s*([\d,]+)\s*/\s*([\d,]+)", s04)
    out["levels_sse"] = [_num(x) for x in mm.groups()] if mm else None
    out["level_note"] = ("八指数全部仍在 MA20 下方，没有一条均线被收复 → 反弹是「深跌后的技术修复」"
                         if any("没有一条均线被收复" in ln for ln in s04.split("\n")) else None)
    return s0


def _parse_md_news_and_sectors(md, out, quote_rows):
    s1 = _section(md, r"^## 一、", r"^## 二、")
    out["news_pre"] = [
        {"t": r[0], "m": r[1], "v": r[2],
         "tone": ("pos" if "✅" in r[2] else "neg" if "🔴" in r[2] else "warn" if "🟡" in r[2] else "neutral")}
        for r in _table_rows(_section(s1, r"### 1\.1", r"### 1\.2"))
        if len(r) >= 3 and r[0] != "消息面"
    ]
    inc = []
    for r in _table_rows(_section(s1, r"### 1\.2", r"### 1\.3")):
        if len(r) >= 3 and r[0] != "增量消息":
            a = r[2]
            hg, hr = "🟢" in a, "🔴" in a
            inc.append({"t": r[0], "b": r[1], "a": a,
                        "tone": "mixed" if (hg and hr) else "pos" if hg else "neg" if hr else "neutral"})
    out["news_inc"] = inc

    driver = {"head": "", "rows": [], "net": [], "mutual": [], "src": []}
    for ln in _section(s1, r"### 1\.3", r"^## 二、").split("\n"):
        t = ln.strip()
        if (mm := re.fullmatch(r"\*\*(.+?)\*\*", t)) and not driver["head"]:
            driver["head"] = _strip_marks(mm.group(1))
        elif (mm := re.fullmatch(r"(\d+)\.\s*\*\*(.+?)\*\*：(.+)", t)):
            driver["rows"].append({"n": mm.group(1), "k": _strip_marks(mm.group(2)), "d": _strip_marks(mm.group(3))})
        elif (mm := re.fullmatch(r"- (🟢|🔴|🟡|⚠)\s*(.+?)[：:](.+)", t)):
            tone = {"🟢": "pos", "🔴": "neg", "🟡": "warn", "⚠": "danger"}[mm.group(1)]
            driver["net"].append({"tone": tone, "k": _strip_marks(mm.group(2)), "v": _strip_marks(mm.group(3))})
    driver["mutual"] = _bullets(_section(md, r"### 消息层互验", r"^## 七、"))
    if (mm := re.search(r"(OH-Works/[^\s`）]+\.md)", s1)):
        driver["src"].append(mm.group(1))
    out["news_driver"] = driver

    mm = re.search(r"asof\s*([\d:]+)", s1)
    out["news_asof_pre"] = mm.group(1) if mm else None
    mm = re.search(r"盘后 → 复盘执行时点\s*([\d\-x:]+)", s1)
    out["news_asof_inc"] = mm.group(1) if mm else None

    s2 = _section(md, r"^## 二、", r"^## 三、")
    mm = re.search(r"多头板块扩至\s*(\d+)\s*个（([\d/]+)\s*为\s*(\d+)\s*个）", s2)
    out["sector_multi_n"] = int(mm.group(1)) if mm else None
    out["sector_multi_prev_n"] = int(mm.group(3)) if mm else None
    out["sector_multi_prev_disp"] = mm.group(2) if mm else None
    out["sector_multi_note"] = next(
        ("MD 2.1：" + _strip_marks(ln.strip().lstrip("> ").replace("结构性特征：", ""))
         for ln in s2.split("\n") if "多头板块扩至" in ln and ln.strip().startswith(">")), None)
    mm = re.search(r"（([^（）]*?电池[^（）]*?)）合计\s*(\d+)\s*家", s2)
    out["ladder_chain"] = ({"members": [x.strip() for x in mm.group(1).split("+") if x.strip()],
                            "sum": int(mm.group(2))} if mm else None)
    mm = re.search(r"是\*?\*?唯一有跨板块梯队的方向\*?\*?（(.+?)）", s2)
    out["ladder_chain_note"] = ("MD 2.2：唯一有跨板块梯队的方向（" + mm.group(1) + "）") if mm else None
    out["ladder_md_verdict"] = next((_after_colon(ln, "塔型判读") for ln in s2.split("\n") if "塔型判读" in ln), None)

    s23 = _section(s2, r"### 2\.3", r"### 2\.4")
    out["anomaly_notes_raw"] = []
    for ln in s23.split("\n"):
        if "重点归因" in ln:
            out["anomaly_notes_raw"] = [seg.strip().strip("。") for seg in (_after_colon(ln, "重点归因") or "").split("；") if seg.strip()]
            break
    out["anomaly_flow_summary"] = None
    for ln in s23.split("\n"):
        if "资金主线" in ln and (i := ln.split("资金主线", 1)[1].find("：")) >= 0:
            out["anomaly_flow_summary"] = "MD 2.3：资金主线 = " + _strip_marks(ln.split("资金主线", 1)[1][i + 1:]).strip("。")
            break

    q2 = next((q["text"] for q in quote_rows if q["kind"] == "我的判断" and q["s_no"] == "二"), "")
    verdict = []
    if q2 and "①" in q2:
        m1 = re.search(r"①", q2)
        for seg in [x.strip().strip("；;。") for x in re.split(r"[①②③④]", q2[m1.start():] if m1 else q2) if x.strip()]:
            t = re.sub(r"（[^）]*）", "", seg.split("，")[0]).strip()
            t = (t[:24] + "…") if len(t) > 26 else t
            if t and t != seg:
                verdict.append({"t": t, "d": seg})
                if len(verdict) >= 3:
                    break
    out["sector_verdict"] = verdict


def _parse_md_sentiment_and_positions(md, date, out):
    s3 = _section(md, r"^## 三、", r"^## 四、")
    mm = re.search(r"连板晋级率\s*[\d\-]+\s*\*?\*?降至\s*(\d+)%", s3)
    out["promotion_today"] = _num(mm.group(1)) if mm else None
    out["promotion_note"] = "高度断层扩大" if "高度断层在扩大" in s3 else None
    out["premium_miss"] = ("缺数：" + date[5:] + " 溢价率脚本未落库（MD 缺口 4）"
                           if "溢价率" in s3 and "未落库" in s3 else None)
    unseal = []
    for ln in s3.split("\n"):
        t = ln.strip()
        if t.startswith(("- ❌", "- ✅")):
            body = _strip_marks(t[3:].strip())
            mm = re.match(r"^(.*?)（(.+)）$", body)
            unseal.append({"item": mm.group(1) if mm else body,
                           "hit": t.startswith("- ✅"), "detail": mm.group(2) if mm else ""})
    out["unseal"] = unseal
    out["watch"] = [_strip_marks(mm.group(1))
                    for ln in _section(s3, r"\*\*次日观察点\*\*", r"^> ").split("\n")
                    if (mm := re.match(r"^\d+\.\s*(.+)$", ln.strip()))]
    out["quality_warn"] = next((_after_colon(ln, "攻守含义") for ln in s3.split("\n") if "攻守含义" in ln), None)

    s4 = _section(md, r"^## 四、", r"^## 五、")
    s41 = _section(s4, r"### 4\.1", r"### 4\.2")
    out["pos_rows"], out["manual_summary"] = _parse_pos_table(s4), _parse_manual_summary(s4)
    acc_line = next((ln for ln in s41.split("\n") if "总资产" in ln and "日变动" in ln), None)
    out["account"] = None
    if acc_line:
        m1 = re.search(r"日变动\s*\*?\*?([−\-][\d,]+\.\d+)", acc_line)
        m2 = re.search(r"日变动[^（]*（\*?\*?([−\-][\d.]+)%", acc_line)
        m3 = re.search(r"——\s*\*?\*?(.+?)\*?\*?（主因", acc_line)
        m4 = re.search(r"（主因\s*([^）]+)）", acc_line)
        note = _strip_marks(m3.group(1)) if m3 else ""
        if m4:
            note = (note + "（主因 " + m4.group(1) + "）") if note else ("主因 " + m4.group(1))
        out["account"] = {"day_delta": _num(m1.group(1)) if m1 else None,
                          "day_delta_pct": _num(m2.group(1)) if m2 else None, "note": note}
    out["trade_today"] = None
    for ln in s41.split("\n"):
        if "当日成交" in ln and ln.strip().startswith("-"):
            mm = re.search(r"：(.+?)\s+(\d{6})\s*\*?\*?(BUY|SELL)\s*([\d,]+)\s*@([\d.]+)\*?\*?（(\d{2}:\d{2}:\d{2})）——(.+)", ln)
            if mm:
                out["trade_today"] = {"name": mm.group(1), "code": mm.group(2), "side": mm.group(3),
                                      "qty": int(mm.group(4).replace(",", "")), "price": _num(mm.group(5)),
                                      "time": mm.group(6), "note": _strip_marks(mm.group(7))}
            break
    out["pos_sector"] = {}
    for ln in s41.split("\n"):
        if "持仓板块对照" in ln:
            for mm in re.finditer(r"([\u4e00-\u9fa5A-Za-z0-9]+)（([^（）]+)）", ln):
                if mm.group(1) != "持仓板块对照":
                    out["pos_sector"][mm.group(1)] = _strip_marks(mm.group(2).replace("，pct ", " ").replace("／state ", "／"))
            break
    out["risk"] = next((_after_colon(ln, "风险提示") for ln in s41.split("\n")
                        if "风险提示" in ln and ln.strip().startswith(">")), None)
    return s4


def _parse_md_gates_and_plan(md, s4, out):
    s42 = _section(s4, r"### 4\.2", r"^## 五、")
    gate_rows = []
    for ln in s42.split("\n"):
        if (mm := re.match(r"^-\s*\*\*(J\d[^*]*)\*\*：(.+)$", ln.strip())):
            k, body = _strip_marks(mm.group(1)), _strip_marks(mm.group(2))
            v, detail = (body.split("——", 1) + [""])[:2] if "——" in body else (body, "")
            gate_rows.append({"k": k, "v": v.strip(), "detail": detail.strip(),
                              "tone": "danger" if ("⚠" in ln or "不可用" in v) else "none"})
    out["gate_rows"] = gate_rows
    gates = []
    for ln in s42.split("\n"):
        if not (mm := re.match(r"^-\s*\*\*(大盘层|板块层|个股层)\*\*：(.+)$", ln.strip())):
            continue
        layer, body = mm.group(1), _strip_marks(mm.group(2))
        lamp = m2.group(1) if (m2 := re.search(r"\*\*(红|黄|绿)\*\*", ln)) else "—"
        head = re.sub(r"温度\s+温和", "温度温和", re.sub(r"[\d.]+°C\s*", "", body.split("→")[0].strip().rstrip("→ ").strip()))
        ptr = ""
        if layer == "板块层":
            head = re.sub(r"（低于大盘）", "低于大盘", re.sub(r"L2 多头\s*[\d.]+%", "L2 截面多头占比", head))
            ptr = " → 数值见三层传导"
        elif layer == "大盘层":
            ptr = " → 数值见大盘块"
        gates.append({"layer": layer, "lamp": lamp, "detail": (head + ptr).strip() or body})
    out["gates"] = gates
    out["gate_verdict"] = next((_strip_marks(ln.strip().lstrip("- ").strip().lstrip("→ ").strip())
                                for ln in s42.split("\n") if "无个股层标的" in ln), None)

    tomorrow, cur = [], None
    for ln in _section(md, r"^## 五、", r"^## 六、").split("\n"):
        t = ln.strip()
        if (mm := re.match(r"^(\d+)\.\s*(?:[⭐★✱*]\s*)?\*\*(.+?)\*\*：?(.*)$", t)):
            cur = {"p": int(mm.group(1)), "k": _strip_marks(mm.group(2)), "v": _strip_marks(mm.group(3)), "subs": []}
            tomorrow.append(cur)
        elif (mm := re.match(r"^-\s+(.+)$", t)) and cur is not None:
            cur["subs"].append(_strip_marks(mm.group(1)))
    for it in tomorrow:
        if it["subs"]:
            it["v"] = "；".join(it["subs"]) if not it["v"] else it["v"] + "；" + "；".join(it["subs"])
        kk = it["k"]
        it["tone"] = ("danger" if ("风险" in kk or "处置" in kk) else
                      "pos" if "催化" in kk else
                      "warn" if any(x in kk for x in ("持续", "延续", "确认", "观察")) else "neutral")
    out["tomorrow"] = tomorrow
    out["gaps"] = [
        {"k": re.sub(r"（[^）]*）", "", mm.group(1)).strip(), "v": _strip_marks(mm.group(2))}
        for ln in _section(md, r"^## 七、", r"^\*产物").split("\n")
        if (mm := re.match(r"^- \[ \]\s*(?:[⚠⏳]\s*)?\*\*(.+?)\*\*：(.+)$", ln.strip()))
    ]


def parse_md(md_text: str, date: str, *, err_cls: Any = RuntimeError) -> dict:
    md = (md_text or "").replace("\r\n", "\n").replace("\r", "\n")
    m = re.search(r"^# 日复盘 (\d{4}-\d{2}-\d{2})（(.+)）\s*$", md, re.M)
    if not m:
        raise err_cls("复盘 MD 缺少标准标题行（# 日复盘 YYYY-MM-DD（…））")
    parts = [p.strip() for p in m.group(2).split("·")]
    out: dict = {
        "date": m.group(1), "weekday": parts[0] if parts else "",
        "title": " · ".join(parts[1:]) if len(parts) > 1 else "",
        "one": _after_colon(_find_line(md, "> 🎯"), "🎯") or "",
        "three": [x.strip().strip("；;。") for x in re.split(r"[①②③④⑤]", _after_colon(_find_line(md, "> 📌"), "📌") or "") if x.strip()],
        "next": _after_colon(_find_line(md, "> 🚨"), "🚨") or "",
        "caliber": _after_colon(_find_line(md, "> 口径"), "口径") or "",
        "temp_line": _after_colon(_find_line(md, "> 温度"), "温度") or "",
        "exec_note": _after_colon(_find_line(md, "> 备注"), "备注") or "",
    }
    if not (out["one"] or out["three"]):
        raise err_cls("复盘 MD 缺少 🎯/📌 结论带（视为损坏）")

    quote_rows = _quotes_by_section(md)
    out["quote_rows"] = quote_rows
    out["quotes"] = [q["text"] for q in quote_rows if q["kind"] == "我的判断"]
    key_line = _find_line(md, "**关键数**：") or _find_line(md, "**关键数**:")
    out["key_nums"] = ([x.strip() for x in re.split(r"｜", _after_colon(_strip_marks(key_line)) or "") if x.strip()]
                       if key_line else [])
    out["questions"] = _parse_questions(md)

    s0 = _parse_md_market(md, out)
    _parse_md_news_and_sectors(md, out, quote_rows)
    s4 = _parse_md_sentiment_and_positions(md, date, out)
    _parse_md_gates_and_plan(md, s4, out)

    out["gate_factors"], out["gate_final"] = _parse_gate_factors(s0)
    out["scenarios"] = _parse_scenarios(md)
    out["policy_chain"] = _parse_policy_chain(md)
    return out
