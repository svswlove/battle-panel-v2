# -*- coding: utf-8 -*-
"""核心每日复盘 AI 提示词工坊与 API 直出引擎。"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from app.core import ai_service, paths
from app.core.contract import get_hook

_WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
_REPO_PREFIXES = ("888880", "204", "1318")
_INDEX_NAMES = {
    "000001.SH": "上证指数", "399001.SZ": "深证成指", "399006.SZ": "创业板指",
    "000688.SH": "科创50", "000300.SH": "沪深300", "000905.SH": "中证500", "000016.SH": "上证50",
}
_FALLBACK_CANONICAL_SPEC = (
    "必须包含 `# 日复盘 YYYY-MM-DD（周X · 短标题）`、速览带（数据时点/温度/指令）、`🎯/📌/🚨` 三卡、"
    "`**关键数**`、`### 0.2 资金主体三层`、`### 0.3 宽基指数全景` 表、`0AMV v3 + T+0 攻防`、消息认账卡与明日开关；"
    "每节先给 1–2 句 `> 💡 **本节判断**：...` 短卡，再列 2–4 条简短要点，严禁密密麻麻大段文字墙。"
)


def _extract_canonical_review_spec(daily_md: str) -> str:
    text = str(daily_md or "").strip()
    if not text:
        return _FALLBACK_CANONICAL_SPEC
    parts: list[str] = []
    for start_pat, end_pat in ((r"^##\s+0\.", r"^##\s+1\."), (r"^##\s+2\.", r"^##\s+6\.")):
        if m0 := re.search(start_pat, text, flags=re.M):
            sub = text[m0.start():]
            m1 = re.search(end_pat, sub, flags=re.M)
            if sec := (sub[:m1.start()].strip() if m1 else sub.strip()):
                parts.append(sec)
    return "\n\n".join(parts) if parts else (text or _FALLBACK_CANONICAL_SPEC)


def _build_system_prompt(daily_md: str) -> str:
    spec = _extract_canonical_review_spec(daily_md)
    return (
        "你是买方实战首席 A 股盘后复盘分析师，严格遵循下方 BattlePanel 作战面板唯一每日复盘契约。\n"
        "【5 条不可变硬边界】\n"
        "1. 只能基于提供的数据事实撰写，严禁编造任何未给出的涨跌幅、成交额、份额或个股数据；缺失项一律写 `—`。\n"
        "2. 个股排雷只体检数据中给出的「用户持仓池」与「当日选股池」，空池一行带过，严禁铺排未入选个股或全量 Top30。\n"
        "3. 直接输出纯 Markdown 正文，不要在最外层包裹 ```markdown 代码围栏。\n"
        "4. 严禁在 `🎯 一句话`、`📌 三件事`、`🚨 次日方向` 或正文中写半截话与 `...`/`…` 省略号，每条结论都必须精炼完整成句。\n"
        "5. 全文面向人类阅读，严禁输出任何英文代码枚举或内部缩写（如 `NON_MAINLINE`、`BROKEN`、`INDEX_PRICE_BELOW`、`PRICE_BELOW`、`TTL`、`mkt_state3`、`stealth_dist`、`pp`），一律写成自然中文术语（仅 `**关键数**：AMV ...` 首段前缀保留 `AMV` 以点亮顶部 KPI 条）。\n\n"
        f"【唯一复盘契约规范（自动同步自 references/daily-review.md）】\n{spec}"
    )


def _env_path(key: str, default: Path) -> Path:
    v = os.environ.get(key)
    return Path(v).expanduser().resolve() if v else default


def _ws_dir() -> Path:
    return _env_path("PANEL_V2_WS", paths.WS)


def _data_dir() -> Path:
    return _env_path("PANEL_V2_DATA_DIR", paths.DATA_DIR)


def _out_dir() -> Path:
    return _env_path("PANEL_V2_OUT_DIR", paths.OUT_DIR)


def _review_dir() -> Path:
    return _ws_dir() / "夏天-activity" / "每日复盘"


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:  # noqa: BLE001
        return None


def _ro_sqlite(path: Path) -> sqlite3.Connection | None:
    if not path.is_file():
        return None
    try:
        return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=6)
    except sqlite3.Error:
        try:
            return sqlite3.connect(str(path), timeout=6)
        except sqlite3.Error:
            return None


def _is_demo_workspace() -> bool:
    return (_ws_dir() / ".panel_demo_marker.json").is_file() or (_data_dir() / ".panel_demo_marker.json").is_file()


def _inspect_existing_review(out_file: Path) -> tuple[bool, bool, str]:
    if not out_file.is_file():
        return False, False, "none"
    try:
        with out_file.open("r", encoding="utf-8", errors="replace") as fh:
            head = fh.read(1200)
    except OSError:
        return True, False, "formal"
    if any(tok in head for tok in ("DEMO 数据", "DEMO 演示", "示例行业", "非真实行情")):
        return True, True, "demo"
    if any(tok in head for tok in ("首日真实数据简报", "首日自动引导版", "首日根据你的本地真实数据自动生成", "中性引导档")):
        return True, True, "starter"
    return True, False, "formal"


def _code6(raw: Any) -> str:
    m = re.search(r"(\d{6})", str(raw or ""))
    return m.group(1) if m else ""


def _is_repo(c6: str) -> bool:
    return bool(c6) and (c6 == "888880" or c6.startswith(_REPO_PREFIXES))


def _norm_date(raw: str | None) -> tuple[str, str]:
    digits = "".join(ch for ch in str(raw or "").strip() if ch.isdigit())
    if len(digits) == 8:
        dt.datetime.strptime(digits, "%Y%m%d")
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}", digits
    panel = _data_dir() / "panel"
    for fn in ("amv_regime_latest.json", "sector_temp_latest.json", "selection_latest.json"):
        if isinstance(doc := _read_json(panel / fn), dict):
            cand = str(doc.get("date") or doc.get("trade_date") or (doc.get("meta") or {}).get("asof") or "").strip()
            cd = "".join(ch for ch in cand if ch.isdigit())
            if len(cd) == 8:
                return f"{cd[:4]}-{cd[4:6]}-{cd[6:8]}", cd
    today = dt.date.today()
    return today.strftime("%Y-%m-%d"), today.strftime("%Y%m%d")


def _opt_pos_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        f = float(val)
        return round(f, 4) if f > 0 else None
    except (TypeError, ValueError):
        return None


def collect_user_pools(target_dash: str) -> dict[str, Any]:
    from app.shared.watchlist_groups import item_groups as _wl_item_groups

    panel, out_dir = _data_dir() / "panel", _out_dir()
    mmdd = target_dash.replace("-", "")[4:8]
    wl = _read_json(panel / "watchlist.json") or {}
    real_ledger = _read_json(out_dir / "real_ledger" / "ledger.json") or {}
    real_acct = _read_json(panel / "real_account.json") or {}
    real_pos = _read_json(panel / "real_positions.json") or {}
    sel_pool = _read_json(panel / "selection_pool.json") or {}
    sel_doc = _read_json(panel / "selection_latest.json") or {}
    v3_doc = _read_json(panel / "amv_mainline_v3_latest.json") or {}
    score_doc = _read_json(out_dir / "score" / "latest.json") or {}
    risk_doc = _read_json(panel / "risk_badges_latest.json") or {}

    sel_by_c6: dict[str, dict[str, Any]] = {}
    for g in (sel_doc.get("groups") or []) if isinstance(sel_doc, dict) else ():
        if isinstance(g, dict):
            for r in g.get("rows") or ():
                if isinstance(r, dict) and (c6 := _code6(r.get("code6") or r.get("code"))) and c6 not in sel_by_c6:
                    sel_by_c6[c6] = r

    v3_by_name = {
        str(v["name"]): v for v in ((v3_doc.get("by_code") or {}).values() if isinstance(v3_doc, dict) else ())
        if isinstance(v, dict) and v.get("name")
    }
    v3_stock = (v3_doc.get("stock_summary") or {}) if isinstance(v3_doc, dict) else {}

    score_by_c6: dict[str, dict[str, Any]] = {}
    if isinstance(score_doc, dict) and str((score_doc.get("meta") or {}).get("asof") or "") == target_dash:
        rows = score_doc.get("rows") or []
        if isinstance(rows, dict):
            score_by_c6 = {_code6(k): v for k, v in rows.items() if isinstance(v, dict)}
        elif isinstance(rows, list):
            score_by_c6 = {_code6(v.get("code") or v.get("code6")): v for v in rows if isinstance(v, dict)}

    m5_fresh = isinstance(risk_doc, dict) and str((risk_doc.get("meta") or {}).get("m5_asof") or "") == target_dash
    risk_by_c6 = (risk_doc.get("by_code") or {}) if m5_fresh else {}

    # 汇总三类实盘持仓源
    pos_rows: list[tuple[Any, Any, Any, Any]] = []
    for h in (real_ledger.get("positions") or []) if isinstance(real_ledger, dict) else ():
        if isinstance(h, dict) and (h.get("qty") is None or float(h.get("qty") or 0) > 0):
            pos_rows.append((h.get("code") or h.get("code6") or h.get("ts_code"), h.get("name"), h.get("qty"), h.get("cost_price")))
    for h in (real_acct.get("positions") or real_acct.get("holdings") or []) if isinstance(real_acct, dict) else ():
        if isinstance(h, dict) and (h.get("qty") is None or float(h.get("qty") or 0) > 0):
            pos_rows.append((h.get("code") or h.get("ts_code"), h.get("name"), h.get("qty"), h.get("cost_price") or h.get("cost")))
    if isinstance(real_pos, dict) and str(real_pos.get("status") or "").upper() != "DISCONNECTED":
        if str((real_pos.get("meta") or {}).get("trade_date") or real_pos.get("trade_date") or "") == target_dash:
            for h in real_pos.get("positions") or ():
                if isinstance(h, dict) and float(h.get("qty") or 0) > 0:
                    pos_rows.append((h.get("code") or h.get("ts_code"), h.get("name"), h.get("qty"), h.get("cost_price") or h.get("cost")))

    pos_meta: dict[str, dict[str, Any]] = {}
    for rc, _, qv, cv in pos_rows:
        c6 = _code6(rc)
        if c6 and len(c6) == 6 and not _is_repo(c6):
            cur = pos_meta.setdefault(c6, {"qty": None, "cost_price": None})
            if cur["qty"] is None and (q := _opt_pos_float(qv)) is not None:
                cur["qty"] = q
            if cur["cost_price"] is None and (cp := _opt_pos_float(cv)) is not None:
                cur["cost_price"] = cp

    def _enrich(raw_code: Any, raw_name: Any, src: str, *, cost_price: float | None = None, qty: float | None = None) -> dict[str, Any] | None:
        c6 = _code6(raw_code)
        if not c6 or len(c6) != 6 or _is_repo(c6):
            return None
        sr = sel_by_c6.get(c6) or {}
        ml = sr.get("mainline") or {}
        v2_sn, v2_g = str(ml.get("sn") or ""), str(ml.get("g") or "")
        v3_sec = (v3_by_name.get(v2_sn) if v2_sn else None) or v3_by_name.get(str((v3_stock.get(c6) or {}).get("role_sector_name") or ""))
        v3_g = str((v3_sec or {}).get("grade") or "D") if v3_doc else v2_g
        r3 = (score_by_c6.get(c6) or {}).get("dna_r3_tox")
        stealth = bool((risk_by_c6.get(c6) or {}).get("stealth_dist"))
        tags: list[str] = []
        if v2_g and v3_g and v2_g != v3_g:
            tags.append(f"v2:{v2_g}→v3:{v3_g}")
        elif v3_g:
            tags.append(f"v3:{v3_g}")
        if r3 is not None and float(r3) >= 0.80:
            tags.append(f"R3高危{float(r3):.2f}")
        if stealth:
            tags.append("5m暗中派发")
        pm = pos_meta.get(c6) or {}
        rec: dict[str, Any] = {
            "code": str(raw_code or c6), "code6": c6, "name": str(raw_name or sr.get("name") or c6),
            "src": src, "pct": sr.get("pct"), "v3_grade": v3_g,
            "dna_r3_tox": round(float(r3), 3) if r3 is not None else None, "stealth_dist": stealth, "tags": tags,
        }
        if src == "持仓":
            if (eff_c := cost_price if cost_price is not None else pm.get("cost_price")) is not None:
                rec["cost_price"] = eff_c
            if (eff_q := qty if qty is not None else pm.get("qty")) is not None:
                rec["qty"] = eff_q
        return rec

    holdings, today_pool, seen_h, seen_p = [], [], set(), set()

    def _add(target: list[dict[str, Any]], seen: set[str], rec: dict[str, Any] | None) -> None:
        if rec and rec["code6"] not in seen:
            seen.add(rec["code6"])
            target.append(rec)

    wl_groups = [g for g in (wl.get("groups") or []) if isinstance(g, dict)] if isinstance(wl, dict) else []
    wl_items = [it for it in (wl.get("items") or []) if isinstance(it, dict)] if isinstance(wl, dict) else []
    hold_gids = {"stock_holdings"} | {
        str(g.get("id") or "") for g in wl_groups
        if str(g.get("kind") or "stock") == "stock" and (str(g.get("id") or "") == "stock_holdings" or str(g.get("name") or "").strip() == "持仓")
    }
    for it in wl_items:
        if str(it.get("kind") or "stock") == "stock" and bool(set(_wl_item_groups(it)) & hold_gids):
            _add(holdings, seen_h, _enrich(it.get("code"), it.get("name"), "持仓"))
    for rc, rn, qv, cv in pos_rows:
        _add(holdings, seen_h, _enrich(rc, rn, "持仓", cost_price=_opt_pos_float(cv), qty=_opt_pos_float(qv)))

    mmdd_gids = {str(g.get("id") or "") for g in wl_groups if str(g.get("kind") or "stock") == "stock" and str(g.get("name") or "").strip() == mmdd}
    if mmdd_gids:
        for it in wl_items:
            if str(it.get("kind") or "stock") == "stock" and str(it.get("group") or "") in mmdd_gids:
                _add(today_pool, seen_p, _enrich(it.get("code"), it.get("name"), "选股池"))
    elif isinstance(sel_pool, dict):
        for it in ((sel_pool.get("pools") or {}).get(target_dash) or {}).get("items") or ():
            if isinstance(it, dict):
                _add(today_pool, seen_p, _enrich(it.get("code"), it.get("name"), "选股池"))

    return {"mmdd": mmdd, "holdings_count": len(holdings), "today_pool_count": len(today_pool), "holdings": holdings, "today_pool": today_pool}


def _build_data_digest(target_dash: str, d8: str, pools: dict[str, Any]) -> str:
    data_dir = _data_dir()
    panel = data_dir / "panel"
    lines: list[str] = [f"# {target_dash} 盘后真实数据包（BattlePanel 本地直读）", ""]

    reg = _read_json(panel / "amv_regime_latest.json") or {}
    brd = _read_json(panel / "amv_breadth_latest.json") or {}
    cap = _read_json(panel / "position_cap_latest.json") or {}
    mkt_b = (brd.get("market") or {}) if isinstance(brd, dict) else {}
    ratio_s = f"{float(mkt_b['ratio'])*100:.1f}%" if mkt_b.get("ratio") is not None else "—"
    lines += [
        "## 1. 大盘 AMV 与情绪",
        f"- AMV: {reg.get('amv', '—')} 亿（{reg.get('pct', '—')}%）｜ MA10: {reg.get('ma10', '—')} 亿"
        f" ｜ 状态: {reg.get('state', '—')} ｜ 个股多头占比: {ratio_s} ｜ 总仓上限: {cap.get('final_pct', '—')}%",
    ]

    if (con_tr := _ro_sqlite(data_dir / "track_pool.db")) is not None:
        try:
            con_tr.row_factory = sqlite3.Row
            s_cols = {r[1] for r in con_tr.execute("PRAGMA table_info(sentiment)").fetchall()}
            lb_col = "lb_all" if "lb_all" in s_cols else ("lb2plus" if "lb2plus" in s_cols else None)
            want = [c for c in ("zt_total", "zt_ever", "dt_total", "height", "up_cnt", "down_cnt", "reseal_rate", "stage") if c in s_cols]
            if lb_col:
                want.append(lb_col)
            if want and (row := con_tr.execute(f"SELECT {', '.join(want)} FROM sentiment WHERE trade_date=? AND ts='close'", (d8,)).fetchone()):
                rd = dict(row)
                fi = lambda v: str(int(round(float(v)))) if v is not None else "—"
                ff = lambda v, suf="": f"{float(v):.1f}{suf}" if v is not None else "—"
                lines.append(
                    f"- 情绪({d8}): 涨停 {fi(rd.get('zt_total'))} / 曾涨停 {fi(rd.get('zt_ever'))}"
                    f" · 回封率 {ff(rd.get('reseal_rate'), '%')} · 跌停 {fi(rd.get('dt_total'))}"
                    f" · 连板 {fi(rd.get(lb_col) if lb_col else None)} · 高度 {fi(rd.get('height'))}板"
                    f" · 上涨 {fi(rd.get('up_cnt'))} / 下跌 {fi(rd.get('down_cnt'))} · 阶段={rd.get('stage') or '—'}"
                )
        except sqlite3.Error:
            pass
        finally:
            con_tr.close()

    pb = _read_json(panel / "panic_breadth.json") or {}
    if p_row := next((r for r in reversed(pb.get("series") or []) if isinstance(r, dict) and str(r.get("date") or "").replace("-", "") == d8), None):
        lines.append(
            f"- 250日分位: 恐慌={p_row.get('panic', '—')}({p_row.get('state', '—')})"
            f" · 中位数={float(p_row.get('median_pct') or 0):+.2f}%（分位 {p_row.get('q_median', '—')}%）"
            f" · 跌停分位={p_row.get('q_limit_down', '—')}% · 上涨分位={p_row.get('q_up', '—')}%"
        )

    idx_rendered = False
    if (con_idx := _ro_sqlite(data_dir / "ths_index.db")) is not None:
        try:
            icols = {r[1] for r in con_idx.execute("PRAGMA table_info(index_daily)").fetchall()}
            pick = lambda a, b: a if a in icols else (b if b in icols else "")
            d_col, c_col, cl_col = pick("date", "trade_date"), pick("code", "ts_code"), pick("c", "close")
            o_col, h_col, l_col, tv_col = pick("o", "open") or "NULL", pick("h", "high") or "NULL", pick("l", "low") or "NULL", pick("turnover", "amount") or "NULL"
            if d_col and c_col and cl_col:
                dates = [r[0] for r in con_idx.execute(f"SELECT DISTINCT {d_col} FROM index_daily WHERE {d_col}<=? ORDER BY {d_col} DESC LIMIT 2", (d8,)).fetchall()]
                if dates:
                    codes_in = tuple(_INDEX_NAMES.keys())
                    q_ph = ",".join("?" for _ in codes_in)
                    cur_rows = {r[0]: r[1:] for r in con_idx.execute(f"SELECT {c_col}, {o_col}, {h_col}, {l_col}, {cl_col}, {tv_col} FROM index_daily WHERE {d_col}=? AND {c_col} IN ({q_ph})", (dates[0], *codes_in)).fetchall()}
                    prev_rows = {r[0]: r[1:] for r in con_idx.execute(f"SELECT {c_col}, {cl_col}, {tv_col} FROM index_daily WHERE {d_col}=? AND {c_col} IN ({q_ph})", (dates[1], *codes_in)).fetchall()} if len(dates) > 1 else {}
                    if cur_rows:
                        amt_cur = sum(float(cur_rows[c][4] or 0) for c in ("000001.SH", "399001.SZ") if c in cur_rows) / 1e8
                        amt_prev = sum(float(prev_rows[c][1] or 0) for c in ("000001.SH", "399001.SZ") if c in prev_rows) / 1e8
                        if amt_cur > 0:
                            lines.append(f"- 两市成交: {amt_cur:,.0f} 亿（较前日 {f'{(amt_cur / amt_prev - 1) * 100:+.1f}%' if amt_prev > 0 else '—'}）")
                        lines += ["", "## 2. 七大宽基指数", "| 指数 | 昨收 | 开盘 | 最高 | 最低 | 收盘 | 涨跌幅 | 振幅 |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
                        f2 = lambda v: f"{float(v):.2f}" if v is not None else "—"
                        for code, name in _INDEX_NAMES.items():
                            if code not in cur_rows:
                                continue
                            o, h, l, c, _ = cur_rows[code]
                            pc = prev_rows[code][0] if code in prev_rows else None
                            chg = (c - pc) / pc * 100 if (pc and c is not None) else None
                            amp = (h - l) / pc * 100 if (pc and h is not None and l is not None) else None
                            lines.append(f"| {name} | {f2(pc)} | {f2(o)} | {f2(h)} | {f2(l)} | {f2(c)} | {f'{chg:+.2f}%' if chg is not None else '—'} | {f'{amp:.2f}%' if amp is not None else '—'} |")
                        idx_rendered = True
        except sqlite3.Error:
            pass
        finally:
            con_idx.close()

    if not idx_rendered:
        mq = (_read_json(panel / "intraday.json") or {}).get("market_quotes")
        if isinstance(mq, list) and mq:
            q_by = {str(x.get("code") or ""): x for x in mq if isinstance(x, dict) and x.get("code")}
            rows_fb = [
                f"| {q.get('name') or name} | — | — | — | — | {f'{float(p):.2f}' if (p := q.get('price')) is not None else '—'} | {f'{float(cp):+.2f}%' if (cp := q.get('change_pct')) is not None else '—'} | — |"
                for code, name in _INDEX_NAMES.items() if (q := q_by.get(code))
            ]
            if rows_fb:
                lines += ["", "## 2. 七大宽基指数（intraday.json 快照兜底）", "| 指数 | 昨收 | 开盘 | 最高 | 最低 | 收盘 | 涨跌幅 | 振幅 |", "|---|---:|---:|---:|---:|---:|---:|---:|", *rows_fb]

    lines += ["", "## 3. 资金主体三层"]
    fs, etfm = _read_json(panel / f"fund_subject_{d8}.json") or {}, _read_json(panel / f"etf_minute_flow_{d8}.json") or {}
    if not fs and not etfm:
        lines.append("- 今日资金主体三层数据（fund_subject / etf_minute_flow）未就位，本节按降级口径跳过。")
    else:
        first_s = lambda k: (s[0] if isinstance(s := (fs.get(k) or {}).get("series"), list) and s else {})
        dt_b, lev_s, fb_s = fs.get("dragon_team") or {}, first_s("leverage"), first_s("flow_buckets")
        lines += [
            f"- 宽基指数基金: 官方净申购={dt_b.get('broad_net_yi', '未放数/—')} 亿份 · 盘中分钟判级={((etfm.get('protection') or {}).get('grade') or '无')}",
            f"- 两融（{lev_s.get('date') or '前一交易日'}）: 融资余额 {lev_s.get('rzye_yi', '—')} 亿 · 日变动 {lev_s.get('delta_vs_prev_yi', '—')} 亿",
            f"- 散户主力四档: 超大单 {fb_s.get('super_large_yi', '—')} 亿 / 大单 {fb_s.get('large_yi', '—')} 亿 / 中单 {fb_s.get('medium_yi', '—')} 亿 / 小单 {fb_s.get('small_yi', '—')} 亿",
        ]

    lines += ["", "## 4. 主线周期雷达与当日板块攻防"]
    for mt in ((_read_json(panel / "amv_mainline_v3_latest.json") or {}).get("macro_themes") or [])[:4]:
        if isinstance(mt, dict):
            lines.append(f"- 主线宏主题: {mt.get('theme_name')}（{mt.get('theme_grade')}级 · {mt.get('lifecycle_cn') or mt.get('lifecycle_stage')} · {mt.get('theme_pct', '—')}%）")
    st_doc = _read_json(panel / "sector_temp_latest.json") or {}
    flow_map, d1_map = {}, {}
    if (con_amv := _ro_sqlite(data_dir / "amv_board.db")) is not None:
        try:
            try:
                bf_cols = {r[1] for r in con_amv.execute("PRAGMA table_info(board_flow)").fetchall()}
                if {"board_code", "flow_main"} <= bf_cols:
                    flow_map = {str(c): round(float(v) / 1e4, 2) for c, v in con_amv.execute("SELECT board_code, flow_main FROM board_flow WHERE date=? AND flow_main IS NOT NULL", (target_dash,)).fetchall()}
            except sqlite3.Error:
                pass
            try:
                if cols := {r[1] for r in con_amv.execute("PRAGMA table_info(sector_daily)").fetchall()}:
                    ccol = "code" if "code" in cols else "board_code"
                    d1_map = {str(c): round(float(v) * 100.0, 3) for c, v in con_amv.execute(f"SELECT {ccol}, d1 FROM sector_daily WHERE date=? AND d1 IS NOT NULL", (target_dash,)).fetchall()}
            except sqlite3.Error:
                pass
        finally:
            con_amv.close()
    if l2s := [b for b in (st_doc.get("boards") or []) if isinstance(b, dict) and b.get("level") == "L2"]:
        traps = [b["name"] for b in l2s if float(b.get("pct") or 0) < 0 and d1_map.get(str(b.get("code")), 0.0) > 0][:6]
        if flow_map:
            key_fn = lambda b: flow_map.get(str(b.get("code")), 0.0)
            fmt_b = lambda b: f"{b['name']}({float(b.get('pct') or 0):+.2f}%/d1={d1_map.get(str(b.get('code')), 0):+.3f}pp/主力{key_fn(b):+.1f}亿)"
            lbl_in, lbl_out = "主力净买Top5(L2)", "主力净卖Top5(L2)"
        else:
            key_fn = lambda b: d1_map.get(str(b.get("code")), 0.0)
            fmt_b = lambda b: f"{b['name']}({float(b.get('pct') or 0):+.2f}%/d1={key_fn(b):+.3f}pp)"
            lbl_in, lbl_out = "份额净增Top5(L2)", "份额净减Top5(L2)"
        lines.append(f"- {lbl_in}: " + "；".join(fmt_b(b) for b in sorted(l2s, key=key_fn, reverse=True)[:5]))
        lines.append(f"- {lbl_out}: " + "；".join(fmt_b(b) for b in sorted(l2s, key=key_fn)[:5]))
        if traps:
            lines.append(f"- [⚠下跌日d1>0虚正换手陷阱]: {'、'.join(traps)}（严禁误判吸金）")

    lines += ["", f"## 5. 用户持仓池与当日选股池（{pools['mmdd']}）体检（仅检查这两池）"]
    if not pools["holdings"] and not pools["today_pool"]:
        lines.append("- 今日持仓池 0 只、当日选股池 0 只（空池无需排雷）。")
    else:
        def _fmt_item(x: dict[str, Any]) -> str:
            extras = ([f"成本{float(x['cost_price']):.2f}"] if x.get("cost_price") is not None else []) + (
                [f"{int(qf) if (qf := float(x['qty'])).is_integer() else qf:g}股"] if x.get("qty") is not None else []
            )
            return f"{x['name']}({x['code6']}{(' · ' + '/'.join(extras)) if extras else ''})[{' '.join(x['tags']) if x['tags'] else '✓排雷干净'}]"
        for lbl, arr in (("持仓池", pools["holdings"]), (f"当日选股池({pools['mmdd']})", pools["today_pool"])):
            lines.append(f"- {lbl}: 0 只" if not arr else f"- {lbl}({len(arr)}只): " + "；".join(_fmt_item(x) for x in arr))

    if (con_news := _ro_sqlite(data_dir / "news" / "news.db")) is not None:
        try:
            con_news.row_factory = sqlite3.Row
            n_rows = con_news.execute(
                "SELECT r.time_text, r.title, COALESCE(t.usability,'U0') AS u FROM news_raw r LEFT JOIN news_tag t ON t.uid=r.uid "
                "WHERE r.trade_date=? AND COALESCE(t.usability,'U0') IN ('U1','U2') "
                "ORDER BY CASE COALESCE(t.usability,'U0') WHEN 'U1' THEN 0 ELSE 1 END, r.source_ts DESC LIMIT 12", (d8,)
            ).fetchall()
            if n_rows:
                lines += ["", "## 6. 当日重点快讯 Top 12"] + [f"- [{r['u']} {r['time_text'] or ''}] {str(r['title'] or '').strip()[:80]}" for r in n_rows]
        except sqlite3.Error:
            pass
        finally:
            con_news.close()
    return "\n".join(lines).strip() + "\n"


def _load_skill_docs() -> tuple[str, str]:
    bp = paths.PANEL_V2_DIR / "examples" / "agent_skills" / "battle-panel"
    rd = lambda p: p.read_text(encoding="utf-8") if p.is_file() else ""
    return rd(bp / "SKILL.md"), rd(bp / "references" / "daily-review.md")


def build_review_prompt_bundle(date: str | None = None) -> dict[str, Any]:
    target_dash, d8 = _norm_date(date)
    wd = _WEEKDAYS[dt.datetime.strptime(d8, "%Y%m%d").weekday()]
    ws_dir, data_dir, out_file = _ws_dir(), _data_dir(), _review_dir() / f"日复盘 {target_dash}.md"
    pools = collect_user_pools(target_dash)
    digest = _build_data_digest(target_dash, d8, pools)
    skill_md, daily_md = _load_skill_docs()

    hold_str = "、".join(f"{x['name']}({x['code6']})" for x in pools["holdings"]) or "无（空仓）"
    pool_str = "、".join(f"{x['name']}({x['code6']})" for x in pools["today_pool"]) or "无"
    skill_path = paths.PANEL_V2_DIR / "examples" / "agent_skills" / "battle-panel" / "SKILL.md"
    daily_ref_path, sources_ref_path = skill_path.parent / "references" / "daily-review.md", skill_path.parent / "references" / "data-sources.md"
    exists, existing_is_starter, existing_kind = _inspect_existing_review(out_file)
    guard_prefix = (
        f"⚠【同日正式复盘防覆盖提醒】目标文件 `{out_file.name}` 已存在且为正式复盘稿！\n"
        f"写盘前必须暂停覆盖并先请我三选一：① 保留原稿并取消（默认）；② 备份至非正则路径（如 backup/{out_file.stem}.bak.HHMMSS.md）再重写；③ 基于原稿增量修订。\n\n"
        if existing_kind == "formal" else ""
    )
    return {
        "ok": True, "date": target_dash, "weekday": wd, "output_file": str(out_file),
        "exists": exists, "existing_is_starter": existing_is_starter, "existing_kind": existing_kind,
        "is_demo": _is_demo_workspace(), "pools_summary": pools, "data_digest": digest,
        "agent_prompt": (
            f"{guard_prefix}请帮我生成 {target_dash}（{wd}）的 BattlePanel 每日复盘并直接落盘：\n"
            f"- 工作区目录：{ws_dir}\n- 数据目录：{data_dir}\n"
            f"- 输出文件（严格路径与文件名，UTF-8 无 BOM）：{out_file}\n"
            f"- 唯一复盘契约（请严格按此执行）：`{skill_path}` → `{daily_ref_path}` + `{sources_ref_path}`\n"
            f"- 今日个股体检范围（仅查以下两池，绝不铺排未入选个股或全量 Top30）：\n  - 用户持仓池：{hold_str}\n  - 当日选股池（{pools['mmdd']}）：{pool_str}\n"
        ),
        "standalone_prompt": (
            f"请严格按下方 BattlePanel 唯一每日复盘契约，基于 {target_dash}（{wd}）真实盘后数据生成完整复盘 Markdown：\n"
            f"- 今日个股体检范围：仅点评「用户持仓池（{hold_str}）」与「当日选股池 {pools['mmdd']}（{pool_str}）」，绝不自行扩写其他股票。\n"
            f"- 缺失数据一律写 `—`，严禁编造；直接输出纯 Markdown 正文。\n\n"
            f"【唯一复盘契约规范（同步自 references/daily-review.md）】\n{_extract_canonical_review_spec(daily_md)}\n\n---\n{digest}"
        ),
        "skill_install_prompt": (
            f"请帮我自动安装并绑定 BattlePanel 作战面板的渐进式 AI 技能 `battle-panel`：\n"
            f"- 技能源目录：{skill_path.parent}\n- 工作区目录 (<WorkspaceDir>)：{ws_dir}\n- 数据目录 (<DataDir>)：{data_dir}\n\n"
            f"请读取 `{skill_path}` 并严格按「1. 自动安装与工作区绑定 SOP」执行：完整复制技能目录到你对应的本地技能库，写入 `workspace.json`，自检后向我回报最新数据日期。以后我对你说「写今天复盘」时直接按契约生成即可。"
        ),
        "skill_contract_md": (skill_md + "\n\n---\n\n" + daily_md).strip(),
    }


def _clean_generated_md(raw: str, target_dash: str, wd: str) -> str:
    txt = re.sub(r"<think>[\s\S]*?</think>", "", str(raw or "").strip(), flags=re.I).strip()
    if m := re.match(r"^```(?:markdown|md)?\s*\n([\s\S]*?)\n```\s*$", txt, flags=re.I):
        txt = m.group(1).strip()
    if not txt.startswith("# 日复盘 "):
        txt = f"# 日复盘 {target_dash}（{wd} · AI 盘后复盘）\n\n" + txt
    return txt.rstrip() + "\n"


def generate_review_via_api(*, date: str | None = None, extra_note: str = "", overwrite: bool = False) -> dict[str, Any]:
    t0 = time.perf_counter()
    bundle = build_review_prompt_bundle(date)
    target_dash, wd, out_file = bundle["date"], bundle["weekday"], Path(bundle["output_file"])
    if bundle.get("existing_kind") == "formal" and not overwrite:
        raise FileExistsError(f"{out_file.name} 为同日已有正式复盘，请勾选「覆盖今日已有复盘」后再生成。")
    pools = bundle["pools_summary"]
    hold_str = "、".join(f"{x['name']}({x['code6']})" for x in pools["holdings"]) or "无（空仓）"
    pool_str = "、".join(f"{x['name']}({x['code6']})" for x in pools["today_pool"]) or "无"
    user_msg = (
        f"请生成 {target_dash}（{wd}）的 BattlePanel 每日复盘 Markdown 正文：\n"
        f"- 今日个股体检范围：仅点评「用户持仓池（{hold_str}）」与「当日选股池 {pools['mmdd']}（{pool_str}）」，绝不自行扩写其他股票。\n"
        f"- 严格遵守系统提示词中的唯一复盘契约与 3 条硬边界；直接输出纯 Markdown 正文。\n\n---\n{bundle['data_digest']}"
    )
    if extra := str(extra_note or "").strip():
        user_msg += f"\n\n【用户补充关注点】\n{extra}\n"

    _, daily_md = _load_skill_docs()
    cfg_model = str((ai_service.get_public_config() or {}).get("model") or "").lower()
    is_r = any(k in cfg_model for k in ("r1", "reasoner", "qwq", "o1", "o3"))
    res = ai_service.chat_completion(
        [{"role": "system", "content": _build_system_prompt(daily_md)}, {"role": "user", "content": user_msg}],
        temperature=0.3, max_tokens=8192 if is_r else 4096, timeout_s=240.0 if is_r else 120.0,
    )
    md = _clean_generated_md(res["content"], target_dash, wd)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_file.with_suffix(".md.tmp")
    tmp.write_text(md, encoding="utf-8")
    os.replace(tmp, out_file)

    if callable(inv := get_hook("review.invalidate_scan")):
        try:
            inv()
        except Exception:  # noqa: BLE001
            pass
    return {
        "ok": True, "date": target_dash, "file": out_file.name, "path": str(out_file),
        "bytes": len(md.encode("utf-8")), "model": res["model"],
        "elapsed_s": round(time.perf_counter() - t0, 2), "pools_summary": bundle["pools_summary"],
    }
