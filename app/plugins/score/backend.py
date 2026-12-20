# -*- coding: utf-8 -*-
"""score 插件后端：个股六维打分产物只读托管与扁平投影。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core import paths
from app.shared.values import as_float as _fnum

PRODUCT_DIRNAME, LATEST_FILE = "score", "latest.json"
MAINLINE_PANEL_V3, MAINLINE_PANEL_V2 = "amv_mainline_v3_latest", "amv_mainline_latest"
STALE_AFTER_S = 20 * 3600
REFRESH_HINT = "先跑 夏天-activity\\工具\\stock_score_engine.py（约 15 秒，纯本地前复权+AMV口径）"
PARSE_ERR_HINT = "产物存在但解析失败，重跑 stock_score_engine.py"

MAP_FIELDS = ("score", "grade", "rank")
STRAT_MAP_FIELDS = ("score", "wave_stage", "tags")
SECTOR_MAP_FIELDS = ("score_v5", "rank_v5", "pinch", "tags", "base_score", "grade")
HINTS_MAP_FIELDS = (
    "tier", "wave_stage", "alerts", "highlights", "detail",
    "score", "grade", "sector_score_v5", "sector_rank_v5", "sector_pinch",
)
STRAT_ALIASES = {
    "B1": "B1", "B2": "B2", "B3": "B3",
    "BRICK": "BRICK", "砖形图": "BRICK", "砖型图": "BRICK",
    "NEEDLE": "NEEDLE", "单针": "NEEDLE",
    "F14_LEFT": "F14_LEFT", "左侧底背离": "F14_LEFT",
}
V6_BRICK_TYPE_BADGES = {1: "砖形N型起跳", 2: "砖形横盘起跳", 3: "砖形波段反包"}
_MAP_CACHE: Dict[str, Any] = {"key": None, "payload": None}
_PAYLOAD_CACHE: Dict[str, Any] = {"key": None, "doc": None}
_HINTS_CACHE: Dict[str, Any] = {k: None for k in ("key", "map", "cards", "clean_caps", "v7_shadow", "mainline_grades", "meta")}

_BAD_RULES = (
    ("p02_s2_cool_10d", None, "次高点巨阴", "加速后次高点巨量长阴派发(10日冷却)"),
    ("p02_s2_subpeak_yin", None, "次高点巨阴", "加速后次高点巨量长阴派发(10日冷却)"),
    ("p02_s4_double_top_yin", None, "双头巨量阴", "近40日高位双头双巨量长阴出货"),
    ("is_st", "ST股", "ST股", "ST股风控封顶"),
    ("f17_yin34_locked_3d", "突破口3/4阴量假突破", "假突破阴", "60日高点突破口3/4阴量假突破(硬封顶64.9)"),
    ("is_centipede", "蜈蚣图", "蜈蚣图", "上影频繁/蜈蚣图(硬封顶64.9)"),
    ("is_dead_fish", "低波死鱼", "低波死鱼", "低波无趋势·短线低弹性(禁入S级)"),
    (None, "高位放量长阴", "高位长阴", "高位放量长阴出货风险"),
    (None, "高位放量滞涨", "放量滞涨", "高位放量滞涨/长上影3日未收复(硬封顶64.9)"),
    (None, "弱板孤立暴涨", "弱板孤拉", "弱板块孤立暴涨诱多风险(硬封顶64.9)"),
    (None, "面值退市红线", "面值退市", "股价低于1.05元面值退市红线(D封顶34.9)"),
    (None, "低价面值风险", "低价风险", "股价低于1.50元低价面值风险(C封顶49.9)"),
    (None, "流动性枯竭", "流动性枯竭", "近5日均额低于1000万流动性枯竭(C封顶49.9)"),
    ("is_limit_down", "跌停锁死", "跌停锁死", "封跌停/一字跌停流动性锁死(D封顶34.9)"),
    (None, "天量换手派发", "天量派发", "单日换手>=20%或10日>=150%派发风险(硬封顶64.9)"),
    (None, "近5日炸板", "近5日炸板", "近5日出现涨停炸板大面风险(硬封顶64.9)"),
    (None, "连板妖股防A杀", "连板防A杀", "高位连板妖股防A杀(硬封顶64.9)"),
    (None, "短期A杀中", "短期A杀中", "20日回撤>=20%且5日大跌>=10%(硬封顶64.9)"),
    (None, "次新样本不足", "次新不足", "上市不足119根K线黄线样本不足(硬封顶64.9)"),
    (None, "60日翻倍高位", "60日翻倍", "近60日低点已翻倍，高位慎追"),
)
_X_COVERED = frozenset({"出货冷却期", "次高点巨阴", "双头巨量阴", "假突破阴", "蜈蚣图", "高位长阴", "放量滞涨", "弱板孤拉", "跌停锁死", "面值退市"})
# 2026-12-19 三大窗口态标签 → 引擎 win_tag_meta 键（高位长阴=s1 / 放量滞涨=f4c / 假突破阴=f17）
_WIN_TAG_META_KEYS = {"高位长阴": "s1", "放量滞涨": "f4c", "假突破阴": "f17"}
_ADV_WARN_RULES = (
    ("低价警惕", "低价警惕", "股价低于2.0元，注意低价波动风险"),
    ("低流动性提示", "低流动性", "近5日均额1000-3000万，注意冲击成本"),
    ("一字不可买", "一字涨停", "一字涨停板买不进(禁入S/A)"),
    ("涨停慎追", "涨停慎追", "封涨停次日追高回撤大，慎追"),
    ("换手过热", "换手过热", "单日换手15%-20%偏热，注意筹码松动"),
)
_META_COPY_KEYS = (
    "asof", "generated_at", "coverage", "distribution", "grades",
    "grade_cutoffs", "grade_labels", "weights", "sources", "caliber", "v6", "dna",
)


def product_dir() -> Path:
    return Path(paths.OUT_DIR) / PRODUCT_DIRNAME


def latest_path() -> Path:
    return product_dir() / LATEST_FILE


def _r1(v: Any, nd: int = 1) -> Optional[float]:
    return None if (fv := _fnum(v)) is None else round(fv, nd)


def _map_cache_key(path: Path) -> tuple:
    st = path.stat()
    return (str(path), int(st.st_mtime_ns), int(st.st_size))


def _stat_freshness(path: Path) -> tuple[Any, float, bool]:
    st = path.stat()
    age = max(0.0, datetime.now().timestamp() - st.st_mtime)
    return st, age, age > STALE_AFTER_S


def _read_latest() -> Optional[Dict[str, Any]]:
    path = latest_path()
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_latest_cached() -> Optional[Dict[str, Any]]:
    path = latest_path()
    if not path.is_file():
        return None
    key = _map_cache_key(path)
    if _PAYLOAD_CACHE["key"] == key and _PAYLOAD_CACHE["doc"] is not None:
        return _PAYLOAD_CACHE["doc"]
    if (doc := _read_latest()) is not None:
        _PAYLOAD_CACHE["key"], _PAYLOAD_CACHE["doc"] = key, doc
    return doc


def _parse_codes_filter(codes: str) -> Optional[set]:
    return {c.strip().split(".")[0] for c in str(codes).split(",") if c.strip()} or None if codes else None


def _unavail(reason: str, **extra: Any) -> Dict[str, Any]:
    return {"ok": True, "available": False, **extra, "reason": reason}


def _load_doc_or_err(parse_hint: str = PARSE_ERR_HINT):
    path = latest_path()
    if not path.is_file():
        return None, None, REFRESH_HINT
    doc = _read_latest_cached()
    return (path, None, parse_hint) if doc is None else (path, doc, None)


def _iter_rows(doc: Dict[str, Any], code_set: Optional[set] = None):
    for row in doc.get("rows") or []:
        if (c6 := row.get("code6")) and (code_set is None or str(c6) in code_set):
            yield str(c6), row


def _fresh_hdr(path: Path, meta: Dict[str, Any], **extra: Any) -> Dict[str, Any]:
    _, _, stale = _stat_freshness(path)
    return {"ok": True, "available": True, **extra, "asof": meta.get("asof"), "generated_at": meta.get("generated_at"), "stale": stale}


def build_meta() -> Dict[str, Any]:
    path, base = latest_path(), {"file": LATEST_FILE, "dir": str(product_dir())}
    if not path.is_file():
        return _unavail(REFRESH_HINT, **base)
    if (payload := _read_latest()) is None:
        return _unavail(PARSE_ERR_HINT, **base)
    st, age, stale = _stat_freshness(path)
    meta = payload.get("meta") or {}
    return {
        "ok": True, "available": True, **base,
        "mtime": int(st.st_mtime), "mtime_text": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        "size": int(st.st_size), "age_seconds": int(age), "stale": stale,
        "n_rows": len(payload.get("rows") or []), **{k: meta.get(k) for k in _META_COPY_KEYS},
    }


def build_strategy_map(strat: str = "B1", codes: str = "") -> Dict[str, Any]:
    raw_k = str(strat or "B1").strip()
    canon = STRAT_ALIASES.get(raw_k) or STRAT_ALIASES.get(raw_k.upper()) or "B1"
    hdr = {"strat": canon, "fields": list(STRAT_MAP_FIELDS)}
    path, doc, err = _load_doc_or_err()
    if err or doc is None or path is None:
        return _unavail(err or REFRESH_HINT, **hdr, n=0, map={})
    out_map, has_v5 = {}, False
    for c6_s, row in _iter_rows(doc, _parse_codes_filter(codes)):
        ss = row.get("strat_scores")
        if not isinstance(ss, dict) or canon not in ss:
            continue
        has_v5 = True
        if (sc := ss.get(canon)) is None:
            continue
        stags = row.get("strat_tags") if isinstance(row.get("strat_tags"), dict) else {}
        tags_list = stags.get(canon) if isinstance(stags.get(canon), list) else []
        out_map[c6_s] = [round(float(sc), 1), int(row.get("wave_stage") or 0), tags_list[:2]]
    meta = doc.get("meta") or {}
    if not has_v5:
        return _unavail("当前产物为旧版（无 v5 分策略字段），请重跑 stock_score_engine.py", **hdr, asof=meta.get("asof"), n=0, map={})
    return {
        **_fresh_hdr(path, meta, **hdr),
        "new5_clean_use_base_only": bool((meta.get("v5") or {}).get("new5_clean_use_base_only", True)),
        "n": len(out_map), "map": out_map,
    }


def build_sector_map(sector: str = "", codes: str = "") -> Dict[str, Any]:
    hdr = {"fields": list(SECTOR_MAP_FIELDS)}
    path, doc, err = _load_doc_or_err()
    if err or doc is None or path is None:
        return _unavail(err or REFRESH_HINT, **hdr, n=0, map={})
    sec_f, code_set, out_map, has_v5 = str(sector or "").strip(), _parse_codes_filter(codes), {}, False
    for c6_s, row in _iter_rows(doc, code_set):
        if sec_f and str(row.get("sector_code") or "") != sec_f and str(row.get("best_ml_code") or "") != sec_f:
            continue
        if (sv5 := row.get("score_in_sector_v5")) is None:
            continue
        has_v5 = True
        stags = row.get("sector_tags") if isinstance(row.get("sector_tags"), list) else []
        out_map[c6_s] = [round(float(sv5), 1), row.get("rank_in_sector_v5"), str(row.get("sector_pinch") or ""), stags[:2], _r1(row.get("score")), row.get("grade")]
    meta = doc.get("meta") or {}
    if not has_v5 and not sec_f and code_set is None:
        return _unavail("当前产物为旧版（无 v5 板块核心分），请重跑 stock_score_engine.py", **hdr, asof=meta.get("asof"), n=0, map={})
    return {**_fresh_hdr(path, meta, sector=sec_f or None, **hdr), "n": len(out_map), "map": out_map}


def build_left_div(min_mcap_yi: float = 40.0, limit: int = 50) -> Dict[str, Any]:
    path, doc, err = _load_doc_or_err("产物存在但解析失败")
    if err or doc is None or path is None:
        return _unavail(err or REFRESH_HINT, n=0, rows=[])
    lim, m_min, picked = max(1, min(int(limit or 50), 200)), float(min_mcap_yi or 0.0), []
    for row in doc.get("rows") or []:
        mc = row.get("mcap_yi")
        ss = row.get("strat_scores") if isinstance(row.get("strat_scores"), dict) else {}
        if not row.get("f14_left_signal") or (sc_left := ss.get("F14_LEFT")) is None or (m_min > 0.0 and (mc is None or float(mc) < m_min)):
            continue
        stags = row.get("strat_tags") if isinstance(row.get("strat_tags"), dict) else {}
        picked.append({
            "code6": str(row.get("code6") or ""), "name": str(row.get("name") or ""),
            "sector_code": str(row.get("sector_code") or ""), "sector_name": str(row.get("sector_name") or ""),
            "mcap_yi": _r1(mc), "score_left": round(float(sc_left), 1), "base_score": _r1(row.get("score")),
            "grade": row.get("grade"), "wave_stage": int(row.get("wave_stage") or 0), "tags": (stags.get("F14_LEFT") or [])[:2],
        })
    picked.sort(key=lambda r: (-r["score_left"], -(r["base_score"] or 0.0), r["code6"]))
    return {**_fresh_hdr(path, doc.get("meta") or {}), "min_mcap_yi": m_min, "total": len(picked), "n": min(len(picked), lim), "rows": picked[:lim]}


def _s1_cool_detail(row: Dict[str, Any]) -> str:
    rem: Optional[int] = None
    if row.get("p02_s1_cool_rem") is not None:
        try:
            rem = max(0, int(row["p02_s1_cool_rem"]))
        except (TypeError, ValueError):
            rem = None
    if rem is None and (ds1 := _fnum(row.get("p02_days_since_s1"))) is not None and ds1 >= 0:
        rem = max(0, 15 - int(ds1))
    dt = str(row.get("p02_s1_trigger_date") or "").strip()
    if dt and rem is not None:
        return f"加速高位天量大阴出货({dt}触发，冷却期剩{rem}日)"
    return f"加速高位天量大阴出货冷却期(剩{rem}日)" if rem is not None else "加速高位天量大阴出货冷却期"


def _win_tag_meta(row: Dict[str, Any]) -> Dict[str, Any]:
    m = row.get("win_tag_meta")
    if isinstance(m, str):
        try:
            m = json.loads(m)
        except (ValueError, TypeError):
            m = None
    return m if isinstance(m, dict) else {}


def _win_tag_note(row: Dict[str, Any], key: str) -> str:
    """窗口态标签触发日附注（兼容旧快照无 win_tag_meta）：当日触发 / 前N日触发·未收复。"""
    item = _win_tag_meta(row).get(key) if key else None
    if not isinstance(item, dict):
        return ""
    try:
        ago = int(item.get("ago"))
    except (TypeError, ValueError):
        return ""
    if ago <= 0:
        return "（当日触发）"
    d = str(item.get("d") or "").strip()
    return f"（前{ago}日 {d} 触发·未收复）" if d else f"（前{ago}日触发·未收复）"


def _row_to_hint(row: Dict[str, Any]) -> tuple[list, Dict[str, Any]]:
    risk_flags, sec_tags = set(row.get("risk_flags") or []), set(row.get("sector_tags") or [])
    strat_tags_map = row.get("strat_tags") if isinstance(row.get("strat_tags"), dict) else {}
    all_st = {t for arr in strat_tags_map.values() if isinstance(arr, list) for t in arr}
    atag, ptag, pinch = str(row.get("action_tag") or ""), str(row.get("pos_tag") or ""), str(row.get("sector_pinch") or "")
    wave, grade_reason = int(row.get("wave_stage") or 0), str(row.get("grade_reason") or "")
    broken_c = row.get("broken_c_names") if isinstance(row.get("broken_c_names"), list) else []
    alerts, alert_seen, alert_details, has_bad, has_warn = [], set(), [], False, False

    def _add(kind: str, label: str, det: str) -> None:
        nonlocal has_bad, has_warn
        if label not in alert_seen:
            alert_seen.add(label)
            alerts.append([kind, label])
            if det:
                alert_details.append(det)
            has_bad |= (kind == "bad")
            has_warn |= (kind != "bad")

    # 1) 硬排雷红灯
    if row.get("p02_s1_cool_20d"):
        _add("bad", "出货冷却期", _s1_cool_detail(row))
    dna_tox, dna_sc = _fnum(row.get("dna_r3_tox")), _fnum(row.get("dna_r3_score"))
    for rkey, rflag, lbl, det in _BAD_RULES:
        if rkey == "is_st" and dna_tox is not None and dna_tox >= 0.90:
            ak = int(row.get("dna_idio_akill_120") or 0)
            _add("bad", "独立恶庄", f"近250日独立恶庄毒性{dna_tox * 100:.0f}%(健康分{dna_sc:.0f},近120日独立A杀{ak}次)" if dna_sc is not None else f"近250日独立恶庄毒性{dna_tox * 100:.0f}%")
        if rkey == "is_dead_fish" and row.get("is_low_vol_trend"):
            continue
        if (rkey and row.get(rkey)) or (rflag and rflag in risk_flags):
            _add("bad", lbl, det + _win_tag_note(row, _WIN_TAG_META_KEYS.get(lbl, "")))
    if atag == "O" or ptag == "O":
        _add("bad", "过热封顶", "乖离过热/高位红线(硬封顶64.9)")
    if atag == "X" and not (_X_COVERED & alert_seen):
        _add("bad", "出货风控", "高位出货/弱板孤拉风控(硬封顶64.9)")
    if row.get("broken_primary") or "所属行业走坏" in grade_reason:
        _add("bad", "行业走坏", "所属主行业走坏(C级)，逆风降级封顶")
    elif "所属板块走坏" in grade_reason:
        _add("bad", "板块走坏", "所属板块走坏(C级)，逆风降级封顶")

    # 2) 橙色警示
    for cond, lbl, det in (
        (row.get("p02_s5_top_green_fat"), "顶部绿肥红瘦", "高位顶部阴量大于阳量(绿肥红瘦警惕)"),
        (bool(row.get("is_dead_fish")) and bool(row.get("is_low_vol_trend")), "低波稳爬", "低波趋势上行·短线低弹性(禁入S级)"),
        ("V1巨阴未复" in risk_flags, "巨阴未复", "近60日存在未收复放量巨阴(提示，不封顶)"),
        (dna_tox is not None and 0.80 <= dna_tox < 0.90, "恶庄警惕", f"近250日独立恶庄毒性{(dna_tox or 0) * 100:.0f}%(健康分{dna_sc:.0f},偏高警惕)" if dna_sc is not None else f"近250日独立恶庄毒性{(dna_tox or 0) * 100:.0f}%(警惕)"),
        (row.get("p03_has_down_keyk_20d"), "向下关键K", "近20日存在未收复放量向下关键K压制"),
        (pinch == "head" or "妖股/冲刺防A杀" in sec_tags or "中小盘冲刺防A杀" in all_st, "冲刺防A杀", "第3波冲刺/中小盘高位防A杀"),
        ("连板妖股防A杀" in all_st and "冲刺防A杀" not in alert_seen, "连板防A杀", "短期连板妖股，谨防A杀"),
        ("右肩顶背离警惕" in all_st, "顶背离警惕", "右肩放量顶背离，防见顶回落"),
        ("换手发散>=38%" in risk_flags, "换手偏躁", f"10日换手{float(row['turn_10d']):.0f}%偏躁(禁入S级)" if row.get("turn_10d") is not None else "换手偏躁(禁入S级)"),
        (atag == "B" or ptag == "B", "突破慎追", "突破次日追高胜率偏低，等回踩"),
        ((bw := row.get("bias_w")) is not None and float(bw) >= 12.0 and "过热封顶" not in alert_seen, "偏离白线", f"距白线偏离+{float(bw or 0):.1f}%，注意追高回撤"),
        (row.get("broken_concept_soft") or "关联概念走坏" in grade_reason, "概念逆风", f"关联概念走坏(C级: {'、'.join(str(x) for x in broken_c[:2]) if broken_c else '部分概念'})，柔和扣分"),
    ):
        if cond:
            _add("warn", lbl, det)
    adv_flags = set(row.get("advisory_flags") or []) if isinstance(row.get("advisory_flags"), list) else set()
    for af, at, ad in _ADV_WARN_RULES:
        if af in adv_flags:
            _add("warn", at, ad)
    if row.get("p02_s3_step_down"):
        _add("warn", "阶梯放量跌", "加速新高后阶梯放量下跌(谨慎接刀，不盲目割肉)")
    if row.get("left_side_high_score") or "左侧超跌分高" in grade_reason:
        _add("warn", "左侧超跌", "趋势未入多头但超跌分高，限B级观察")
    if pinch == "tail" and not has_bad and not ({"板块走坏", "行业走坏"} & alert_seen):
        _add("warn", "板块后排", "板块内靠后跟风/弱势股")

    # 3) 正向亮点
    highlights, hl_seen = [], set()
    def _hl(lbl: str) -> None:
        if lbl not in hl_seen:
            hl_seen.add(lbl)
            highlights.append(lbl)

    sec_rank, sv5_val = row.get("rank_in_sector_v5"), row.get("score_in_sector_v5")
    above_lt, ywl = row.get("above_lt"), _fnum(row.get("dim_ywl_trend"))
    bull_ok = (above_lt is None or bool(above_lt)) and (ywl is None or ywl > 0.0)
    if not has_bad and pinch != "red":
        if bool(row.get("support_flip_hold")) and bull_ok:
            _hl("顶底互换")
        if pinch == "core":
            _hl("流畅中军" if "流畅拉升中军" in sec_tags else "板块核心")
        if "板块挨打抗跌" in sec_tags and bull_ok:
            _hl("板块抗跌")
        if ("上方阻力薄" in sec_tags or "上方阻力薄" in all_st) and bull_ok:
            _hl("阻力较薄")
        if bool(row.get("f14_left_signal")) and wave == 0:
            _hl("左侧底背离")
        if bull_ok:
            if (v := _fnum(row.get("p05_b1_peak_shrink_doji"))) is not None and v >= 70.0:
                _hl("B1极致地量")
            if (p13 := int(row.get("p13_brick_pattern_type") or 0)) in V6_BRICK_TYPE_BADGES:
                _hl(V6_BRICK_TYPE_BADGES[p13])
            for cond, lbl in (
                ((v := _fnum(row.get("p14_brick_health"))) is not None and v >= 80.0, "健康砖形图"),
                ((v := _fnum(row.get("p15_needle_slope_wash"))) is not None and v >= 65.0, "主升单针洗"),
                (bool(row.get("p03_pit_rim_hold")), "守住关键K"),
                ((v := _fnum(row.get("p04_smoothness"))) is not None and v >= 65.0, "走势流畅"),
                ("红肥绿瘦呼吸顺" in all_st or "红肥绿瘦" in all_st, "红肥绿瘦"),
                ("守住点火大阳" in all_st, "守住点火阳"),
                ("下影暗接强" in all_st, "下影承接强"),
                (bool(row["f04_break_qual_v61"]) if "f04_break_qual_v61" in row else ("蓄势过前高" in all_st), "蓄势过前高"),
                (bool(row["f07_stop_sweet_v61"]) if "f07_stop_sweet_v61" in row else ("止损防线舒服" in all_st), "防线舒服"),
                (atag == "P" or ptag == "P", "缩量回踩"),
                (atag == "S" or ptag == "S", "贴白线支撑"),
            ):
                if cond:
                    _hl(lbl)
        if isinstance(sec_rank, int) and 1 <= sec_rank <= 5 and sv5_val is not None and float(sv5_val) >= 65.0 and not ({"流畅中军", "板块核心"} & hl_seen):
            _hl("板块前排")

    # 4) 排序档位 + 大白话摘要 + 卡片
    tier = (0 if has_bad else 1 if has_warn else 4 if (pinch == "core" or wave == 2 or row.get("grade") == "S") else 3 if (highlights or wave == 1) else 2)
    det_parts: list[str] = []
    if alert_details:
        det_parts.extend(alert_details[:2])
        if highlights and len(det_parts) < 3:
            det_parts.append("亮点：" + "、".join(highlights[:2]))
    else:
        if (wd := {1: "第1波建仓", 2: "第2波拉升鱼身", 3: "第3波冲刺鱼尾"}.get(wave)):
            det_parts.append(wd)
        if highlights:
            det_parts.append("亮点：" + "、".join(highlights[:3]))
        if grade_reason and len(det_parts) < 3:
            det_parts.append(grade_reason)

    entry = [tier, wave, alerts[:3], highlights[:3], "；".join(det_parts[:3]), _r1(row.get("score")), row.get("grade"), _r1(sv5_val), sec_rank, pinch]
    ss = row.get("strat_scores") if isinstance(row.get("strat_scores"), dict) else {}
    card: Dict[str, Any] = {
        "name": str(row.get("name") or ""), "sector_code": str(row.get("sector_code") or ""),
        "sector_name": str(row.get("sector_name") or ""), "mcap_yi": _r1(row.get("mcap_yi")),
        "rank": int(row["rank"]) if row.get("rank") is not None else None,
        "mainline_grade": str(row.get("mainline_grade") or ""), "grade_reason": grade_reason,
        "strat_scores": {k: round(float(v), 1) for k, v in ss.items() if v is not None},
        "broken_c_names": broken_c[:4], "left_side_high_score": bool(row.get("left_side_high_score")),
        "support_flip_hold": bool(row.get("support_flip_hold")), "flipped_support": _fnum(row.get("flipped_support")),
        "cyq_winner": _fnum(row.get("cyq_winner")), "cyq_poc": _fnum(row.get("cyq_poc")),
        "sr250_d_overhead": _fnum(row.get("sr250_d_overhead")), "sr250_overhead_src": str(row.get("sr250_overhead_src") or ""),
    }
    v6_card = {k: _r1(row.get(k)) for k in ("score_clean_v6", "p04_smoothness", "p05_b1_peak_shrink_doji", "p14_brick_health") if _fnum(row.get(k)) is not None}
    if row.get("grade_clean_v6"):
        v6_card["grade_clean_v6"] = row["grade_clean_v6"]
    if row.get("p02_s1_cool_20d"):
        v6_card["p02_s1_cool_rem"] = int(row.get("p02_s1_cool_rem") or 0)
        if row.get("p02_s1_trigger_date"):
            v6_card["p02_s1_trigger_date"] = str(row["p02_s1_trigger_date"])
    if v6_card:
        card["v6"] = v6_card
    if (v7_sc := _fnum(row.get("score_ortho_v7"))) is not None:
        card["ortho_v7"] = {
            "score": round(v7_sc, 1), "grade": str(row.get("grade_ortho_v7") or ""),
            **{kd: fv for ks, kd in (("dim_ywl_bull_gated", "d_bull"), ("dim_amv_cs_ols20_mcap", "d_amv"), ("dim_calm_v7_mcap", "d_calm")) if (fv := _r1(row.get(ks))) is not None},
        }
    if dna_tox is not None:
        card["dna"] = {
            "r3_tox": round(dna_tox, 4), "r3_score": round(dna_sc, 1) if dna_sc is not None else round((1.0 - dna_tox) * 100.0, 1),
            "r1_pct": _r1(row.get("dna_r1_pct"), 4), "r2_pct": _r1(row.get("dna_r2_pct"), 4),
            "badge": str(row.get("dna_badge") or ""), "sec_vol_pct": _r1(row.get("sec_vol_pct"), 4),
            "sec_vol_badge": str(row.get("sec_vol_badge") or ""), "idio_akill_120": int(row.get("dna_idio_akill_120") or 0),
            "victim_akill_120": int(row.get("dna_victim_akill_120") or 0), "idio_fbrk_250": int(row.get("dna_idio_fbrk_250") or 0),
            "drift_alarm": bool(row.get("dna_drift_alarm")), "ver": str(row.get("dna_ver") or "r3_v1"),
        }
    return entry, card


def _load_mainline_doc(ctx: Any) -> tuple[Dict[str, Any], str]:
    fn = getattr(ctx, "panel_json", None)
    if not callable(fn):
        return {}, ""
    for key, ver in ((MAINLINE_PANEL_V3, "v3"), (MAINLINE_PANEL_V2, "v2")):
        try:
            doc = fn(key)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(doc, dict) and (isinstance(doc.get("stock_summary"), dict) or isinstance(doc.get("by_code"), dict)):
            return doc, ver
    return {}, ""


def _enrich_card_mainline(card: Dict[str, Any], code6: str, ml_doc: Dict[str, Any], ml_ver: str) -> Dict[str, Any]:
    out = dict(card)
    ss = ss_raw if isinstance(ss_raw := (ml_doc.get("stock_summary") or {}).get(code6), dict) else None
    by_code = ml_doc.get("by_code") if isinstance(ml_doc.get("by_code"), dict) else {}
    p_code = str((ss.get("primary_sector_code") if ss else "") or out.get("sector_code") or "").strip()
    p_info = by_code.get(p_code) if (p_code and isinstance(by_code.get(p_code), dict)) else {}
    if ss is None and not p_info:
        return out
    pick = lambda sk, info, ik, fb="", up=False: (lambda s: s.upper() if up else s)(str((ss.get(sk) if ss else "") or info.get(ik) or fb).strip())
    p_name, p_grade = pick("primary_sector_name", p_info, "name", out.get("sector_name") or ""), pick("primary_grade", p_info, "grade", up=True)
    b_code = str((ss.get("best_ml_code") if ss else "") or p_code or "").strip()
    b_info = by_code.get(b_code) if (b_code and isinstance(by_code.get(b_code), dict)) else {}
    if p_code and not out.get("sector_code"):
        out["sector_code"] = p_code
    if p_name and not out.get("sector_name"):
        out["sector_name"] = p_name
    out.update({
        "mainline_grade": p_grade, "sector_mainline_grade": p_grade, "sector_mainline_label": pick("primary_label", p_info, "label"),
        "best_mainline_code": b_code, "best_mainline_name": pick("best_ml_name", b_info, "name", p_name),
        "best_mainline_level": pick("best_ml_level", b_info, "level", up=True),
        "best_mainline_grade": pick("best_ml_grade", b_info, "grade", p_grade, up=True),
        "best_mainline_label": pick("best_ml_label", b_info, "label"), "mainline_ver": ml_ver,
    })
    return out


def build_hints_map(codes: str = "", ctx: Any = None) -> Dict[str, Any]:
    hdr, path = {"fields": list(HINTS_MAP_FIELDS)}, latest_path()
    if not path.is_file():
        return _unavail(REFRESH_HINT, **hdr, n=0, map={})
    key = _map_cache_key(path)
    if _HINTS_CACHE["key"] == key and _HINTS_CACHE["map"] is not None:
        full_map, full_cards, meta_info = _HINTS_CACHE["map"], _HINTS_CACHE["cards"], _HINTS_CACHE["meta"]
        full_clean, full_v7, full_ml = _HINTS_CACHE["clean_caps"] or {}, _HINTS_CACHE["v7_shadow"] or {}, _HINTS_CACHE["mainline_grades"] or {}
    else:
        if (doc := _read_latest_cached()) is None:
            return _unavail(PARSE_ERR_HINT, **hdr, n=0, map={})
        full_map, full_cards, full_clean, full_v7, full_ml = {}, {}, {}, {}, {}
        for c6_s, row in _iter_rows(doc):
            full_map[c6_s], full_cards[c6_s] = _row_to_hint(row)
            sc_base, sc_cln = _fnum(row.get("score")), _fnum(row.get("score_clean_v6"))
            if sc_base is not None and sc_cln is not None and round(sc_cln, 1) < round(sc_base, 1):
                full_clean[c6_s] = [round(sc_cln, 1), row.get("grade_clean_v6") or row.get("grade")]
            if (v7_sc := _fnum(row.get("score_ortho_v7"))) is not None:
                full_v7[c6_s] = [round(v7_sc, 1), str(row.get("grade_ortho_v7") or "")]
            if (mg := str(row.get("mainline_grade") or "").strip().upper()) in {"S", "A", "B", "C"}:
                full_ml[c6_s] = mg
        meta = doc.get("meta") or {}
        meta_info = {"asof": meta.get("asof"), "generated_at": meta.get("generated_at")}
        _HINTS_CACHE.update(key=key, map=full_map, cards=full_cards, clean_caps=full_clean, v7_shadow=full_v7, mainline_grades=full_ml, meta=meta_info)

    base_res = _fresh_hdr(path, meta_info, **hdr)
    if (code_set := _parse_codes_filter(codes)) is None:
        return {**base_res, "n": len(full_map), "map": full_map, "clean_caps": full_clean, "v7_shadow": full_v7, "mainline_grades": full_ml}
    sub_map = {c: full_map[c] for c in code_set if c in full_map}
    ml_doc, ml_ver = _load_mainline_doc(ctx)
    if ml_doc:
        sub_cards = {c: _enrich_card_mainline(full_cards[c], c, ml_doc, ml_ver) for c in sub_map}
        sub_ml = {c: mg_u for c in sub_map if (mg_u := str(full_ml.get(c) or sub_cards[c].get("best_mainline_grade") or sub_cards[c].get("mainline_grade") or "").strip().upper()) in {"S", "A", "B", "C"}}
    else:
        sub_cards, sub_ml = {c: full_cards[c] for c in sub_map}, {c: full_ml[c] for c in sub_map if c in full_ml}
    return {
        **base_res, "n": len(sub_map), "map": sub_map, "cards": sub_cards,
        "clean_caps": {c: full_clean[c] for c in sub_map if c in full_clean},
        "v7_shadow": {c: full_v7[c] for c in sub_map if c in full_v7}, "mainline_grades": sub_ml,
    }


def build_map() -> Dict[str, Any]:
    hdr, path = {"fields": list(MAP_FIELDS)}, latest_path()
    if not path.is_file():
        return _unavail(REFRESH_HINT, **hdr, map={}, n=0)
    key = _map_cache_key(path)
    if _MAP_CACHE["key"] == key and _MAP_CACHE["payload"] is not None:
        return _MAP_CACHE["payload"]
    if (payload := _read_latest()) is None:
        return _unavail(PARSE_ERR_HINT, **hdr, map={}, n=0)
    flat, tags = {}, {}
    for c6_s, row in _iter_rows(payload):
        flat[c6_s] = [_r1(row.get("score")), row.get("grade"), row.get("rank")]
        if isinstance(atag := row.get("action_tag"), str) and atag:
            tags[c6_s] = atag
    st, _, _ = _stat_freshness(path)
    meta = payload.get("meta") or {}
    out = {**_fresh_hdr(path, meta, **hdr), "caliber": meta.get("caliber"), "mtime": int(st.st_mtime), "n": len(flat), "map": flat, "tags": tags}
    _MAP_CACHE["key"], _MAP_CACHE["payload"] = key, out
    return out


def register(ctx) -> APIRouter:
    router = APIRouter()
    for p, fn in (("/meta", build_meta), ("/map", build_map), ("/strategy_map", build_strategy_map),
                  ("/sector_map", build_sector_map), ("/left_div", build_left_div)):
        router.add_api_route(p, fn, methods=["GET"])

    @router.get("/rows")
    def rows():
        if (payload := _read_latest()) is None:
            return JSONResponse({"error": "score product missing", "path": str(latest_path()), "hint": REFRESH_HINT}, status_code=503)
        return payload

    @router.get("/hints_map")
    def hints_map(codes: str = ""):
        return build_hints_map(codes=codes, ctx=ctx)

    return router
