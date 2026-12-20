# -*- coding: utf-8 -*-
"""tools/selection_engine.py · 公用版经典规则选股引擎与插槽运行器（纯 Python 标准库）。"""
from __future__ import annotations

import argparse, contextlib, datetime as dt, importlib.util, os, re, sys, time
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.lib.indicators import yellow_white_lines  # noqa: E402
from tools import selection_public_core as pub  # noqa: E402
from tools._common import default_data_dir, default_ws, fmt_d10, now_str, read_json, ro_connect, today_d8, utf8_stdout, write_json_atomic  # noqa: E402

WS, DATA_DIR_DEFAULT = default_ws(), default_data_dir()
OUT_DIR_DEFAULT = Path(os.environ.get("PANEL_V2_OUT_DIR") or (DATA_DIR_DEFAULT / "panel_v2"))
DISCLAIMER = "公用版经典规则选股引擎（B1/B2/B3/B4/单针/砖形图三档/动能/周B1，同日互斥去重、0 绿砖），仅供研究参考。"
A_SHARE_RE = re.compile(r"^(60[0135]|68[89])\d{3}\.SH$|^(00[0123]|30[01])\d{3}\.SZ$|^(43|83|87|88|92)\d{4}\.BJ$")
SLOT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
BAR_WINDOW, SQL_LOOKBACK_DAYS = 500, 600
GROUP_ORDER: Tuple[str, ...] = ("精选Top30", "B1", "B2", "B3", "B4", "单针", "动能", "砖形图", "周B1", "池内买点", "共振")
SELECTION_GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("精选Top30", ()), ("B1", ("B1_Y", "B1_W", "TOP_RES", "B1_Q")), ("B2", ("B2",)), ("B3", ("B3",)), ("B4", ("B4",)),
    ("单针", ("A_GOLD", "B_WHITE")), ("动能", ("MOM",)), ("砖形图", ("ZHU_P", "ZHU_O", "ZHU_W")), ("周B1", ("WEEK_B1",)), ("池内买点", ()), ("共振", ()),
)
SIG_META: Dict[str, Tuple[str, str, str]] = {
    "B1_Y": ("B1", "y", "B1·阳线转强（J<16 + RSI6 上行 + 收阳）"), "B1_W": ("B1", "w", "B1·低位整理（ENV_OK + J<16）"),
    "TOP_RES": ("B1", "r", "B1·砖首转强（砖型图首根走强 + J 低位）"), "B1_Q": ("B1", "q", "B1·吸筹回踩（倍量吸筹后缩量回踩）"),
    "B2": ("B2", "q", "B2 放量突破"), "B3": ("B3", "y", "B3 回踩缩量（B2 次日缩量企稳）"), "B4": ("B4", "w", "B4 温和承接（B2 次日温和量能企稳）"),
    "A_GOLD": ("针", "y", "黄金针（长短期 RSV 极值洗盘）"), "B_WHITE": ("针", "w", "白金针（高位持续承接洗盘）"),
    "MOM": ("动", "mo", "动能选股"), "WEEK_B1": ("周", "wk", "周线B1（每周五更新）"),
    "ZHU_P": ("砖", "p", "砖形图·终极起爆（均线多头 + 3~12天动态横盘 + 反转确立）"),
    "ZHU_O": ("砖", "y", "砖形图·单日反包起爆（均线多头 + 昨日缩量下折 + 今日转强反包）"),
    "ZHU_W": ("砖", "w", "砖形图·反转确立（昨日绿砖 + 今日红砖力度≥66%）"),
}
_SIG_TO_GROUP = {sc: gk for gk, scodes in SELECTION_GROUPS for sc in scodes}
_CORE_RESONANCE_GROUPS = frozenset(("B1", "B2", "B3", "B4", "砖形图", "单针", "周B1", "动能"))
_ISO_WEEK_CACHE: Dict[str, Optional[Tuple[int, int]]] = {}
_WEEK_FRI_CACHE: Dict[Tuple[int, int], str] = {}

def _read_json_opt(path: Path) -> Dict[str, Any]:
    return d if isinstance(d := read_json(path), dict) else {}

def _badge_of(sig: str, custom_meta: Optional[Dict[str, Tuple[str, str, str]]] = None) -> Dict[str, str]:
    meta = (custom_meta or {}).get(sig) or SIG_META.get(sig)
    return {"label": str(meta[0]), "cls": str(meta[1]), "desc": str(meta[2])} if meta else {"label": str(sig)[:6], "cls": "y", "desc": str(sig)}

_round_opt = lambda val, nd=1: round(float(val), nd) if (val is not None and pub._is_num(val)) else None

def compute_kdj(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], n: int = 9) -> Tuple[List[float], List[float], List[float]]:
    ks, ds, js, k, d = [], [], [], 50.0, 50.0
    for i, cl in enumerate(closes):
        hhv, llv = max(highs[max(0, i - n + 1) : i + 1]), min(lows[max(0, i - n + 1) : i + 1])
        rsv = 50.0 if (hhv - llv) <= 1e-12 else (cl - llv) / (hhv - llv) * 100.0
        k = (2.0 / 3.0) * k + (1.0 / 3.0) * rsv
        d = (2.0 / 3.0) * d + (1.0 / 3.0) * k
        ks.append(k)
        ds.append(d)
        js.append(3.0 * k - 2.0 * d)
    return ks, ds, js

def compute_brick_series(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], n: int = 4) -> List[float]:
    _ = n
    return pub.compute_brick_series(highs, lows, closes)

def _cached_iso_week(d8: str) -> Optional[Tuple[int, int]]:
    if d8 not in _ISO_WEEK_CACHE:
        try:
            iso = dt.date(int(d8[:4]), int(d8[4:6]), int(d8[6:8])).isocalendar()
            _ISO_WEEK_CACHE[d8] = (int(iso[0]), int(iso[1]))
        except ValueError:
            _ISO_WEEK_CACHE[d8] = None
    return _ISO_WEEK_CACHE[d8]

def _cached_week_friday(wk: Tuple[int, int]) -> str:
    return _WEEK_FRI_CACHE.setdefault(wk, dt.date.fromisocalendar(wk[0], wk[1], 5).strftime("%Y%m%d"))

def aggregate_weekly_bars(bars: Sequence[Tuple[Any, ...]]) -> List[Tuple[str, float, float, float, float, float]]:
    weeks, cur_key, acc = [], None, ("", 0.0, 0.0, 0.0, 0.0, 0.0)
    for row in bars:
        d8, bo, bh, bl, bc, bv = str(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])
        if (wk := _cached_iso_week(d8)) is None:
            continue
        if wk != cur_key:
            if cur_key is not None:
                weeks.append(acc)
            cur_key, acc = wk, (d8, bo, bh, bl, bc, bv)
        else:
            acc = (d8, acc[1], max(acc[2], bh), min(acc[3], bl), bc, acc[5] + bv)
    if cur_key is not None:
        weeks.append(acc)
    return weeks

def aggregate_completed_weekly_bars(bars: Sequence[Tuple[Any, ...]], end_d8: str) -> List[Tuple[str, float, float, float, float, float]]:
    cut = str(end_d8).replace("-", "")[:8]
    return [w for w in aggregate_weekly_bars(bars) if (wk := _cached_iso_week(w[0])) is not None and _cached_week_friday(wk) <= cut]

def evaluate_stock_signals(
    bars: Sequence[Tuple[Any, ...]], *, code: str = "", is_st: bool = False, is_mainline_leader: bool = False,
    float_shares: float = 0.0, is_watch: bool = False, has_earnings_ok: bool = True, amv_state: str = "",
    ml_info: Optional[Dict[str, Any]] = None, score_rec: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    _ = (code, is_st, is_mainline_leader, is_watch, has_earnings_ok, amv_state, ml_info, score_rec)
    if (n_all := len(bars)) < 25:
        return None
    dates_all = [str(b[0]) for b in bars]
    opens_all, highs_all, lows_all, closes_all, vols_all = ([float(b[k]) for b in bars] for k in (1, 2, 3, 4, 5))
    closes_raw_all = [float(b[6]) if len(b) >= 7 and b[6] is not None else float(b[4]) for b in bars]
    if closes_all[-1] <= 0.0 or closes_all[-2] <= 0.0:
        return None
    weekly_tuple, cur_mcap = None, ((float_shares * closes_raw_all[-1] / 1e8) if float_shares > 0 else pub.NAN)
    if n_all >= 550 and pub._gte(cur_mcap, 200.0) and len(wk_bars := aggregate_completed_weekly_bars(bars, dates_all[-1])) >= 114:
        weekly_tuple = (*([w[k] for w in wk_bars] for k in (1, 2, 3, 4, 5)), [cur_mcap] * len(wk_bars))
    sl = slice(-BAR_WINDOW, None) if n_all > BAR_WINDOW else slice(None)
    dates, opens, highs, lows, closes, vols, closes_raw = (arr[sl] for arr in (dates_all, opens_all, highs_all, lows_all, closes_all, vols_all, closes_raw_all))
    sigs, nd_short, nd_long, B = pub.eval_stock_last(opens, highs, lows, closes, vols, [(float_shares * cr / 1e8) if float_shares > 0 else pub.NAN for cr in closes_raw], weekly_bars=weekly_tuple)
    return _pack_eval_result(dates=dates, highs=highs, lows=lows, closes=closes, closes_raw=closes_raw, vols=vols, sigs=sigs, nd_short=nd_short, nd_long=nd_long, st_now=B["ST_T1"][-1], j_now=B["J"][-1], sig_to_group=_SIG_TO_GROUP) if sigs else None

def _pack_eval_result(*, dates: Sequence[str], highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], closes_raw: Sequence[float], vols: Sequence[float], sigs: List[str], nd_short: float, nd_long: float, st_now: float, j_now: float, sig_to_group: Dict[str, str], custom_hint: str = "") -> Dict[str, Any]:
    _ = highs
    n, i = len(closes), len(closes) - 1
    c_now, v_now, c_prev = closes[i], vols[i], closes[i - 1]
    pct = (c_now / c_prev - 1.0) * 100.0 if c_prev > 0 else 0.0
    vol5_prev = sum(vols[max(0, i - 5) : i]) / float(max(1, min(5, i)))
    vol_ratio, mav_pct = ((v_now / vol5_prev) if vol5_prev > 0 else 1.0), (((c_now / st_now - 1.0) * 100.0) if (pub._is_num(st_now) and st_now > 0) else 0.0)
    yellow, white = yellow_white_lines(closes)
    ts0, def_low = max(0, n - 30), min(lows[max(0, i - 20) : i + 1])
    dist_pct = round((c_now / def_low - 1.0) * 100.0, 2) if def_low > 0 else 0.0
    groups_hit = list(dict.fromkeys(g for s in sigs if (g := sig_to_group.get(s))))
    prim = groups_hit[0] if groups_hit else (sigs[0] if sigs else "选股")
    return {
        "sigs": sigs, "groups_hit": groups_hit, "pct": round(pct, 2), "close": round(c_now, 2), "close_raw": round(closes_raw[i], 2),
        "vol": v_now, "vol_ratio": round(vol_ratio, 2), "mav_pct": round(mav_pct, 2), "j": _round_opt(j_now, 1),
        "pin": {"short": _round_opt(nd_short, 1), "long": _round_opt(nd_long, 1)},
        "spark": {"close": [round(closes[k], 2) for k in range(ts0, n)], "yellow": [None if yellow[k] is None else round(yellow[k], 2) for k in range(ts0, n)], "white": [round(white[k], 2) for k in range(ts0, n)]},
        "defense": {"kind": "N型", "label": "20日结构低位", "line": "LOW20", "price": round(def_low, 2), "status": "above" if c_now >= def_low else "below", "rule": "近20日结构低点防守", "distance_pct": dist_pct},
        "zg": {"ok": True, "reasons": [], "pass": {g: True for g in groups_hit}, "fail": {}, "t1": groups_hit, "t2": []},
        "zg_clean": True, "zg_tier": 1, "zg_strats": groups_hit, "zg_buy_hint": custom_hint or f"{prim}：距白线{mav_pct:+.1f}% · 量比{vol_ratio:.2f} · 20日防线 {def_low:.2f} (+{dist_pct:.1f}%)", "kline_asof": fmt_d10(dates[-1]),
    }

def _formula_helpers() -> Dict[str, Any]:
    return {**{k: getattr(pub, k) for k in ("MA", "EMA", "SMA", "HHV", "LLV", "REF", "SUM", "STD", "CROSS", "COUNT", "EVERY", "BARSLAST", "VALUEWHEN", "compute_brick_series", "base_vars")}, "yellow_white_lines": yellow_white_lines}

def _load_custom_formula(slot_id: str, out_dir: Path) -> Tuple[Callable[[Any, Dict[str, Any]], Any], Dict[str, Any]]:
    if not SLOT_ID_RE.fullmatch(slot_id) or slot_id in ("default", "public_classic"):
        raise ValueError(f"非法自定义插槽 ID：{slot_id!r}")
    formulas_dir, formula_path = (out_dir / "selection" / "formulas").resolve(), ((out_dir / "selection" / "formulas") / f"{slot_id}.py").resolve()
    try:
        formula_path.relative_to(formulas_dir)
    except ValueError as exc:
        raise ValueError(f"公式路径越界：{slot_id!r}") from exc
    if not formula_path.is_file():
        raise FileNotFoundError(f"自定义公式脚本不存在：{formula_path}")
    spec = importlib.util.spec_from_file_location(f"_panel_v2_sel_slot_{slot_id}", formula_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载自定义公式：{formula_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(fn := getattr(module, "evaluate", None)):
        raise ValueError(f"公式脚本缺少可调用的 evaluate(bars, ctx)：{formula_path}")
    return fn, dict(raw_meta) if isinstance(raw_meta := getattr(module, "SLOT_META", None), dict) else {}

def _normalize_custom_return(ret: Any, default_sig: str) -> Tuple[List[str], str]:
    if not ret:
        return [], ""
    raw_sigs, hint = (ret.get("sigs") or ret.get("signals") or [], str(ret.get("hint") or "").strip()) if isinstance(ret, dict) else (ret, "")
    if raw_sigs is True:
        return [default_sig], hint
    if isinstance(raw_sigs, str):
        return ([raw_sigs.strip()] if raw_sigs.strip() else []), hint
    return (list(dict.fromkeys(s for x in raw_sigs if (s := str(x or "").strip()))), hint) if isinstance(raw_sigs, (list, tuple, set)) else ([], hint)

def _fetch_live_bars_map(ts_codes: Sequence[str], log=print) -> Dict[str, Tuple[str, float, float, float, float, float, float]]:
    try:
        from eltdx import TdxClient  # noqa: PLC0415
    except ImportError:
        log("[selection][live] 缺 eltdx，回退使用最新收盘 K 线")
        return {}
    today8, full_to_ts, out = today_d8(), {p[1].lower() + p[0]: ts for ts in ts_codes if len(p := str(ts).split(".")) == 2 and len(p[0]) == 6}, {}
    full_list = list(full_to_ts)
    try:
        with TdxClient(timeout=15, probe_hosts=False) as cli:
            for i in range(0, len(full_list), 80):
                with contextlib.suppress(Exception):
                    for s in cli.quotes.get_snapshots(full_list[i : i + 80]) or ():
                        ts, last = full_to_ts.get(str(getattr(s, "full_code", "") or "").lower()), float(getattr(s, "last_price", 0) or 0)
                        if ts and last > 0:
                            op = float(getattr(s, "open_price", 0) or 0) or last
                            out[ts] = (today8, op, float(getattr(s, "high_price", 0) or 0) or max(op, last), float(getattr(s, "low_price", 0) or 0) or min(op, last), last, float(getattr(s, "total_hand", 0) or 0) * 100.0, last)
    except Exception as exc:  # noqa: BLE001
        log(f"[selection][live] eltdx 快照拉取异常（回退收盘口径）：{type(exc).__name__}: {exc}")
    return out

def _build_group_sigs_and_filters(sel_groups: Sequence[Tuple[str, Sequence[str]]] = SELECTION_GROUPS, custom_sig_meta: Optional[Dict[str, Tuple[str, str, str]]] = None):
    kdj_f = [{"type": "kdj_ma", "label": "KDJ与均线"}]
    return {gk: [{"code": sc, **_badge_of(sc, custom_sig_meta)} for sc in scs] for gk, scs in sel_groups if scs}, {"B1": list(kdj_f), "B2": list(kdj_f), "B3": list(kdj_f), "B4": list(kdj_f), "动能": list(kdj_f), "单针": [*kdj_f, {"type": "pin_rsv", "label": "长短期", "defaults": {"long_min": 80, "short_max": 30}}]}

def _selection_doc_envelope(meta: Dict[str, Any], date: str, amv_regime: Dict[str, Any], ml_meta: Dict[str, Any], asof: Dict[str, str], industries: List[str], concepts: List[str], group_sigs, group_filters, board_map: Dict[str, Any], rule: str, groups_out: List[Dict[str, Any]], hits: int, scored: int, warnings: List[str]) -> Dict[str, Any]:
    return {
        "meta": meta, "date": date, "amv_regime": amv_regime, "mainline_meta": ml_meta,
        "leader_pullback_watch": {"amv_state": amv_regime.get("state", ""), "count": 0, "rows": []},
        "asof": asof, "filters": {"mcap_min": None, "mcap_max": None},
        "filter_options": {"industries": industries, "concepts": concepts, "ma": {"jMax": 13, "shortOverLong": 0.995, "closeOverLong": 0.995}, "defaults": {"zgClean": True}},
        "group_sigs": group_sigs, "group_filters": group_filters, "board_map": board_map,
        "hot_concepts": {"asof": date, "window_days": 5, "level": "CONCEPT", "rule": rule, "boards": [], "stocks": {}},
        "stats": {"hits": hits, "groups": len(groups_out), "scored": scored}, "warnings": warnings, "score_warn": [], "groups": groups_out,
    }

def build_selection_snapshot(
    data_dir: Path, panel_dir: Optional[Path] = None, *, out_path: Optional[Path] = None,
    out_dir: Optional[Path] = None, slot: str = "", asof: Optional[str] = None, live: bool = False, dry_run: bool = False, log=print,
) -> Dict[str, Any]:
    t0, ddir = time.time(), Path(data_dir).expanduser().resolve()
    pdir, odir = (Path(panel_dir).expanduser().resolve() if panel_dir else (ddir / "panel")), (Path(out_dir).expanduser().resolve() if out_dir else (ddir / "panel_v2"))
    slot_key = str(slot or "").strip()
    is_custom_slot = bool(slot_key and slot_key != "public_classic")
    if slot_key and (not SLOT_ID_RE.fullmatch(slot_key) or slot_key == "default"):
        raise ValueError(f"非法插槽 ID：{slot_key!r}")
    target = Path(out_path).expanduser().resolve() if out_path else ((odir / "selection" / f"slot_{slot_key}.json") if slot_key else (pdir / ("selection_live.json" if live else "selection_latest.json")))
    if not (track_db := ddir / "track_pool.db").is_file():
        raise FileNotFoundError(f"track_pool.db 不存在：{track_db}")

    custom_fn, custom_meta, custom_sig_meta, slot_name, slot_desc = None, {}, {}, ("通用选股" if not is_custom_slot else slot_key), DISCLAIMER
    if is_custom_slot:
        custom_fn, custom_meta = _load_custom_formula(slot_key, odir)
        for it in (_read_json_opt(odir / "selection" / "slots_config.json").get("slots") or []):
            if isinstance(it, dict) and str(it.get("id") or "") == slot_key:
                slot_name, slot_desc = str(it.get("name") or slot_name), str(it.get("desc") or slot_desc)
                break
        slot_name = str(custom_meta["name"]) if (custom_meta.get("name") and slot_name == slot_key) else slot_name
        slot_desc = str(custom_meta["desc"]) if (custom_meta.get("desc") and slot_desc == DISCLAIMER) else slot_desc
        if isinstance(custom_meta.get("sig_meta"), dict):
            custom_sig_meta = {str(sk): (str(sv[0]), str(sv[1]), str(sv[2])) for sk, sv in custom_meta["sig_meta"].items() if isinstance(sv, (list, tuple)) and len(sv) >= 3}

    names_raw = _read_json_opt(ddir / "stock_names.json")
    src_names = names_raw.get("names") if isinstance(names_raw.get("names"), dict) else names_raw
    names_map = {str(k).split(".")[0].zfill(6): str(v) for k, v in src_names.items()} if isinstance(src_names, dict) else {}
    regime_doc, ml_doc = _read_json_opt(pdir / "amv_regime_latest.json"), (_read_json_opt(pdir / "amv_mainline_v3_latest.json") or _read_json_opt(pdir / "amv_mainline_latest.json"))
    amv_state = str(regime_doc.get("state") or ((ml_doc.get("meta") or {}).get("amv_regime") or {}).get("state") or "")
    score_doc = _read_json_opt(odir / "score" / "latest.json") or _read_json_opt(ddir / "panel_v2" / "score" / "latest.json")
    wl_codes = {str(it["code"]).split(".")[0].zfill(6) for it in (_read_json_opt(pdir / "watchlist.json").get("items") or []) if isinstance(it, dict) and str(it.get("kind") or "stock") == "stock" and it.get("code")}
    score_by_c6 = {str(rc).split(".")[0].zfill(6): r for r in (score_doc.get("rows") or []) if isinstance(r, dict) and (rc := (r.get("code") or r.get("code6") or r.get("ts_code")))}
    ml_summary, ml_by_code = (ml_doc.get("stock_summary") if isinstance(ml_doc.get("stock_summary"), dict) else {}), (ml_doc.get("by_code") if isinstance(ml_doc.get("by_code"), dict) else {})
    board_regime_map = {k: str(brec["amv_state"]) for bkey, brec in ml_by_code.items() if isinstance(brec, dict) and brec.get("amv_state") for k in (str(bkey), str(bkey).split(".")[0])}

    sector_by_c6, concepts_by_c6, ind_names, con_names = {}, defaultdict(list), set(), set()
    if (ths_db := ddir / "ths_board.db").is_file():
        with contextlib.closing(ro_connect(ths_db)) as con_t:
            tbls = {r[0] for r in con_t.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if {"board", "board_member"} <= tbls:
                for stk, bc, bn in con_t.execute("SELECT m.stock, b.code, b.name FROM board_member m JOIN board b ON b.code=m.board_code WHERE COALESCE(b.sw_level, 2)=2"):
                    c6, bcs = str(stk).split(".")[0].zfill(6), str(bc)
                    sector_by_c6.setdefault(c6, {"code": bcs, "name": str(bn), "regime": board_regime_map.get(bcs) or board_regime_map.get(bcs.split(".")[0]) or ""})
                    ind_names.add(str(bn))
            if {"concept", "concept_member"} <= tbls:
                for stk, cc, cn in con_t.execute("SELECT m.stock, c.code, c.name FROM concept_member m JOIN concept c ON c.code=m.concept_code"):
                    concepts_by_c6[str(stk).split(".")[0].zfill(6)].append((str(cc), str(cn)))
                    con_names.add(str(cn))

    with contextlib.closing(ro_connect(track_db)) as con_k:
        tbls_k = {r[0] for r in con_k.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        has_factor, float_map = "factor" in tbls_k, {}
        if "float_anchor" in tbls_k:
            fa_cols = {r[1] for r in con_k.execute("PRAGMA table_info(float_anchor)")}
            if (fa_key := ("ts_code" if "ts_code" in fa_cols else ("code" if "code" in fa_cols else None))) and "float_shares" in fa_cols:
                float_map = {str(c).split(".")[0].zfill(6): float(sh) for c, sh in con_k.execute(f"SELECT {fa_key}, float_shares FROM float_anchor") if sh is not None and float(sh) > 0}
        asof8 = str(asof).replace("-", "")[:8] if asof else None
        d_rows = [r[0] for r in (con_k.execute("SELECT DISTINCT trade_date FROM kline WHERE trade_date<=? ORDER BY trade_date DESC LIMIT ?", (asof8, SQL_LOOKBACK_DAYS)) if asof8 else con_k.execute("SELECT DISTINCT trade_date FROM kline ORDER BY trade_date DESC LIMIT ?", (SQL_LOOKBACK_DAYS,)))]
        if not d_rows:
            raise RuntimeError("track_pool.db::kline 无可用交易日")
        min_d8, max_d8, bars_by_ts = min(d_rows), max(d_rows), defaultdict(list)
        signal_date = fmt_d10(max_d8)
        k_sql = ("SELECT k.ts_code, k.trade_date, k.open, k.high, k.low, k.close, k.vol, f.qfq_scale, f.qfq_offset FROM kline k LEFT JOIN factor f ON f.ts_code=k.ts_code AND f.trade_date=k.trade_date WHERE k.trade_date>=? AND k.trade_date<=? ORDER BY k.ts_code, k.trade_date"
                 if has_factor else "SELECT ts_code, trade_date, open, high, low, close, vol, 1.0, 0.0 FROM kline WHERE trade_date>=? AND trade_date<=? ORDER BY ts_code, trade_date")
        for ts, td, o, h, l, c, v, sc, off in con_k.execute(k_sql, (min_d8, max_d8)):
            if A_SHARE_RE.match(ts_s := str(ts)) and c is not None and v is not None:
                c_raw, s, b = float(c), (1.0 if sc is None else float(sc)), (0.0 if off is None else float(off))
                bars_by_ts[ts_s].append((str(td), (float(o) if o is not None else c_raw) * s + b, (float(h) if h is not None else c_raw) * s + b, (float(l) if l is not None else c_raw) * s + b, c_raw * s + b, float(v), c_raw))

    live_bars = _fetch_live_bars_map(list(bars_by_ts), log=log) if live else {}
    if live:
        signal_date = fmt_d10(today_d8())
    ret20_map, u40_rets, all_rets = {}, [], []
    for ts_code, bars in bars_by_ts.items():
        if len(bars) >= 21 and bars[-21][4] > 0 and bars[-1][4] > 0:
            r20 = ret20_map[ts_code] = (bars[-1][4] / bars[-21][4] - 1.0) * 100.0
            if not ts_code.endswith(".BJ"):
                all_rets.append(r20)
                if (sh := float_map.get(ts_code.split(".")[0].zfill(6), 0.0)) > 0 and (bars[-1][6] * sh / 1e8) >= 40.0:
                    u40_rets.append(r20)
    bench_ret20 = (sum(bp) / len(bp)) if (bp := u40_rets or all_rets) else 0.0

    if is_custom_slot:
        raw_groups = custom_meta.get("groups")
        active_sel_groups = [(str(it[0]), tuple(str(x) for x in (it[1] or ()))) for it in (raw_groups or ()) if isinstance(it, (list, tuple)) and len(it) >= 2] if isinstance(raw_groups, (list, tuple)) else []
        if not active_sel_groups:
            default_grp, default_sig = slot_name or slot_key, slot_key.upper()
            active_sel_groups = [(default_grp, (default_sig,))]
            custom_sig_meta.setdefault(default_sig, (default_grp[:4], "y", slot_desc))
        active_group_order, active_sig_to_grp, helpers = [g for g, _ in active_sel_groups], {sc: gk for gk, scs in active_sel_groups for sc in scs}, _formula_helpers()
    else:
        active_group_order, active_sel_groups, active_sig_to_grp, helpers = list(GROUP_ORDER), list(SELECTION_GROUPS), dict(_SIG_TO_GROUP), {}

    grouped, all_hits, board_map, top30_cands, warnings = {g: [] for g in active_group_order}, [], {}, [], []
    custom_errors = evaluated_cnt = live_skipped = 0
    if live and not live_bars:
        log("[selection][live] 实时快照缺失：全池 0 只拿到快照，本轮全部跳过（绝不回落昨收）")
    for ts_code, bars in sorted(bars_by_ts.items()):
        c6 = ts_code.split(".")[0].zfill(6)
        sc_rec = score_by_c6.get(c6)
        nm = names_map.get(c6) or str((sc_rec or {}).get("name") or "").strip() or c6
        is_st, ml_info, sh, lb = "ST" in nm.replace(" ", "").upper(), ml_summary.get(c6) or {}, float_map.get(c6, 0.0), live_bars.get(ts_code)
        if live and lb is None:
            live_skipped += 1
            continue
        eval_bars = (list(bars[:-1]) + [lb] if bars[-1][0] == lb[0] else list(bars) + [lb]) if (lb is not None and bars) else bars
        if not live and eval_bars and eval_bars[-1][0] != max_d8:
            continue
        if is_custom_slot and custom_fn is not None:
            if len(eval_bars) < 25 or eval_bars[-1][4] <= 0 or eval_bars[-2][4] <= 0:
                continue
            evaluated_cnt += 1
            win_bars = eval_bars[-BAR_WINDOW:] if len(eval_bars) > BAR_WINDOW else eval_bars
            closes_w, highs_w, lows_w, vols_w, closes_raw_w = ([b[k] for b in win_bars] for k in (4, 2, 3, 5, 6))
            vol5_p = sum(vols_w[-6:-1]) / 5.0 if len(vols_w) >= 6 else (sum(vols_w[:-1]) / max(1, len(vols_w) - 1))
            ctx_arg = {"code": ts_code, "code6": c6, "name": nm, "is_st": is_st, "float_shares": sh, "mcap_yi": round(closes_raw_w[-1] * sh / 1e8, 2) if sh > 0 else None, "pct": round((closes_w[-1] / closes_w[-2] - 1.0) * 100.0, 2) if closes_w[-2] > 0 else 0.0, "vol_ratio": round(vols_w[-1] / vol5_p, 2) if vol5_p > 0 else 1.0, "helpers": helpers}
            try:
                ret = custom_fn([b[:6] for b in win_bars], ctx_arg)
            except Exception as exc:  # noqa: BLE001
                custom_errors += 1
                if len(warnings) < 5:
                    warnings.append(f"{ts_code}: {type(exc).__name__}: {exc}")
                continue
            sigs, custom_hint = _normalize_custom_return(ret, active_sel_groups[0][1][0] if active_sel_groups[0][1] else slot_key.upper())
            if not sigs:
                continue
            for sc in sigs:
                if sc not in active_sig_to_grp:
                    active_sig_to_grp[sc] = active_group_order[0]
                    custom_sig_meta.setdefault(sc, (sc[:4], "y", f"{slot_name} · {sc}"))
            _, _, js_w = compute_kdj(highs_w, lows_w, closes_w)
            _, white_w = yellow_white_lines(closes_w)
            ev = _pack_eval_result(dates=[b[0] for b in win_bars], highs=highs_w, lows=lows_w, closes=closes_w, closes_raw=closes_raw_w, vols=vols_w, sigs=sigs, nd_short=pub.NAN, nd_long=pub.NAN, st_now=white_w[-1] if white_w else pub.NAN, j_now=js_w[-1] if js_w else pub.NAN, sig_to_group=active_sig_to_grp, custom_hint=custom_hint)
        elif (ev := evaluate_stock_signals(eval_bars, code=ts_code, is_st=is_st, float_shares=sh, is_watch=(c6 in wl_codes), amv_state=amv_state, ml_info=ml_info, score_rec=sc_rec)) is None:
            continue

        mcap_yi, rs_20d = (round((ev["close_raw"] * sh) / 1e8, 1) if sh > 0 else None), (round(ret20_map[ts_code] - bench_ret20, 2) if ts_code in ret20_map else None)
        sec = sector_by_c6.get(c6) or {"code": "", "name": "", "regime": ""}
        sc_raw = (sc_rec or {}).get("score_clean_v6")
        sc_val = float(sc_raw if sc_raw is not None else ((sc_rec or {}).get("score") if (sc_rec or {}).get("score") is not None else 50.0))
        sc_grade, con_pairs, con_obj = str((sc_rec or {}).get("grade_clean_v6") or (sc_rec or {}).get("grade") or "B"), concepts_by_c6.get(c6, [])[:8], None
        if ml_info.get("best_ml_level") == "CONCEPT" and ml_info.get("best_ml_name"):
            cn_main, ml_c_rec = str(ml_info["best_ml_name"]), ml_by_code.get(str(ml_info.get("best_ml_code") or "")) or {}
            con_obj = {"n": cn_main, "src": "ml", "g": ml_info.get("best_ml_grade") or "", "d5": ml_c_rec.get("d5_pp"), "m": ml_c_rec.get("n_members"), "more": [cn for _, cn in con_pairs if cn != cn_main][:4]}
        elif con_pairs:
            con_obj = {"n": con_pairs[0][1], "src": "hot", "more": [cn for _, cn in con_pairs[1:5]]}
        badges = [_badge_of(s, custom_sig_meta) for s in ev["sigs"]]
        row_base: Dict[str, Any] = {
            "code": ts_code, "code6": c6, "name": nm, "badges": badges, "badge": badges[0], "sig": ev["sigs"][0], "sector": sec, "concept": con_obj, "pct": ev["pct"],
            "turnover": round((ev["vol"] / sh) * 100.0, 2) if (sh > 0 and ev["vol"] > 0) else None, "vol_ratio": ev["vol_ratio"], "mav_pct": ev["mav_pct"], "j": ev["j"],
            "rs_u40_20d": rs_20d, "rs_u40_ok": (rs_20d >= 0.0) if rs_20d is not None else None, "mcap_yi": mcap_yi, "mcap_src": "anchor" if mcap_yi is not None else "none", "flow_yi": None,
            "defense": ev["defense"], "defense_src": "custom_python" if is_custom_slot else "public_classic", "pin": ev["pin"], "spark": ev["spark"], "quote_asof": signal_date, "kline_asof": ev["kline_asof"],
            "zg": ev["zg"], "zg_clean": True, "zg_tier": 1, "zg_strats": ev["zg_strats"], "zg_buy_hint": ev["zg_buy_hint"], "score": {"base": round(sc_val, 2), "grade": sc_grade},
            "mainline": {"g": ml_info.get("best_ml_grade") or "D", "st": ml_info.get("best_ml_state") or "NON_MAINLINE", "lb": ml_info.get("best_ml_label") or "", "k": ml_info.get("best_ml_key") or "", "sn": ml_info.get("best_ml_name") or sec.get("name") or "", "c": bool(ml_info.get("any_broken_c")), "cn": list(ml_info.get("broken_c_names") or [])} if ml_info else None,
            "role": {"k": ml_info.get("role_key") or "", "lb": ml_info.get("role_label") or "", "sn": ml_info.get("role_sector_name") or "", "rs": ml_info.get("role_reason") or ""} if ml_info.get("role_key") else None,
        }
        sec_nm, sec_cd = sec.get("name") or "", sec.get("code") or ""
        board_map[c6] = {"industry": sec_nm, "concepts": [cn for _, cn in con_pairs], "ind": [sec_nm] if sec_nm else [], "ind_codes": [sec_cd] if sec_cd else [], "con": [cn for _, cn in con_pairs], "con_codes": [cc for cc, _ in con_pairs]}
        all_hits.append(row_base)
        hit_groups_seen: List[str] = []
        for s in ev["sigs"]:
            if (g_name := active_sig_to_grp.get(s)) and g_name in grouped:
                grouped[g_name].append({**row_base, "group": g_name, "sig": s, "badge": _badge_of(s, custom_sig_meta)})
                if g_name not in hit_groups_seen:
                    hit_groups_seen.append(g_name)
        if not is_custom_slot:
            core_groups = [g for g in hit_groups_seen if g in _CORE_RESONANCE_GROUPS]
            if len(core_groups) >= 2:
                grouped["共振"].append({**row_base, "group": "共振"})
            if c6 in wl_codes:
                grouped["池内买点"].append({**row_base, "group": "池内买点"})
            if not ts_code.endswith(".BJ") and not is_st and (mcap_yi is None or mcap_yi >= 40.0) and (ml_g := str((sc_rec or {}).get("ml_grade") or ml_info.get("best_ml_grade") or "")) != "C":
                top30_cands.append((sc_val + (100.0 if sc_grade in ("S", "A") else 0.0) + (10.0 if ml_g in ("S", "A") else 0.0) + (8.0 if len(core_groups) >= 2 else 0.0), ts_code, row_base))

    if live and live_skipped:
        log(f"[selection][live] 无实时快照跳过 {live_skipped} 只（绝不拿昨收冒充今日盘中信号）")
    if is_custom_slot and evaluated_cnt > 10 and custom_errors > evaluated_cnt * 0.5:
        raise RuntimeError(f"自定义公式在超过一半标的上抛错（{custom_errors}/{evaluated_cnt}）：{warnings[:2]}")
    if not is_custom_slot:
        top30_cands.sort(key=lambda x: (-x[0], x[1]))
        grouped["精选Top30"] = [{**rb, "group": "精选Top30", "zg_rank": idx} for idx, (_, _, rb) in enumerate(top30_cands[:30], 1)]
    for g_name, g_rows in grouped.items():
        if g_name != "精选Top30":
            g_rows.sort(key=lambda r: (2 if ((r.get("mainline") or {}).get("g") == "S") else (1 if ((r.get("mainline") or {}).get("g") == "A") else 0), float((r.get("score") or {}).get("base") or 0.0)), reverse=True)
            for idx, r in enumerate(g_rows, 1):
                r["zg_rank"] = idx
    groups_out = [{"key": g, "name": g, "count": len(grouped[g]), "clean_count": len(grouped[g]), "rows": grouped[g]} for g in active_group_order]
    formula_tier = f"custom_python:{slot_key}" if is_custom_slot else "public_classic"
    meta_doc = {"schema_version": "1.0.0", "document_type": "selection", "generated_at": now_str(), "source": "tools/selection_engine.py" + (f" --slot {slot_key}" if slot_key else "") + (" --live" if live else ""), "producer": "tools/selection_engine.py", "trade_date": signal_date, "signal_date": signal_date, "formula_tier": formula_tier, "slot_id": slot_key or "default", "slot_name": slot_name, "slot_kind": "custom_python" if is_custom_slot else ("builtin_public" if slot_key == "public_classic" else "default"), "disclaimer": slot_desc, "note": slot_desc, **({"mode": "intraday", "live_skipped": live_skipped} if live else {})}
    gs, gf = _build_group_sigs_and_filters(active_sel_groups, custom_sig_meta)
    doc = _selection_doc_envelope(meta_doc, signal_date, {"state": amv_state, "asof": regime_doc.get("date") or signal_date, "amv": regime_doc.get("amv"), "ma10": regime_doc.get("ma10"), "pct": regime_doc.get("pct")}, {"asof": (ml_doc.get("meta") or {}).get("asof") or "", "counts": (ml_doc.get("meta") or {}).get("counts") or {}}, {"signal_date": signal_date, "quote": signal_date, "kline": signal_date, "amv": regime_doc.get("date") or "", "board": signal_date}, sorted(ind_names), sorted(con_names)[:100], gs, gf, board_map, formula_tier, groups_out, len(all_hits), len(grouped.get("精选Top30") or all_hits), warnings)
    if not dry_run:
        write_json_atomic(target, doc, compact=True)
    summary_s = " ".join(f"{g['key']}={g['count']}" for g in groups_out[:8])
    log(f"[selection] 完成（{time.time() - t0:.2f}s）：slot={slot_key or 'default'} date={signal_date} hits={len(all_hits)} {summary_s} dry_run={dry_run}")
    return doc

def build_demo_selection_payload(date: str, recs: Sequence[Dict[str, Any]], book: Dict[str, List[Dict[str, str]]]) -> Dict[str, Any]:
    sample_specs = (("B1", "B1_Y", 0, 0, 1.25, 0.72, 6.4, True), ("B1", "B1_W", 1, 0, -0.65, 0.81, 9.2, True), ("B2", "B2", 2, 0, 4.60, 1.65, 28.5, True), ("B3", "B3", 3, 0, 1.90, 0.82, 41.0, True), ("砖形图", "ZHU_P", 4, 0, 2.35, 1.18, 22.1, True), ("单针", "A_GOLD", 5, 0, 0.45, 0.88, 15.8, True))
    grouped, all_rows, board_map = {g: [] for g in GROUP_ORDER}, [], {}
    for idx, (grp, sig, r_idx, m_idx, pct, vr, j_val, zg_ok) in enumerate(sample_specs, 1):
        rec, m = recs[r_idx % len(recs)], book[recs[r_idx % len(recs)]["code"]][m_idx % len(book[recs[r_idx % len(recs)]["code"]])]
        c6, base_p, badge = m["ticker"], 14.0 + idx * 1.5, _badge_of(sig)
        row = {"code": f"{c6}.SH", "code6": c6, "name": m["name"], "badges": [badge], "badge": badge, "sig": sig, "group": grp, "sector": {"code": rec["code"], "name": rec["name"], "regime": rec["state"]}, "concept": {"n": "示例概念", "src": "ml", "g": "S" if idx <= 2 else "A", "more": []}, "pct": pct, "turnover": round(2.4 + idx * 0.6, 2), "vol_ratio": vr, "mav_pct": 0.8, "j": j_val, "rs_u40_20d": round(6.5 - idx * 0.9, 1), "rs_u40_ok": True, "mcap_yi": round(65.0 + idx * 12.0, 1), "mcap_src": "demo", "flow_yi": None, "defense": {"kind": "N型", "label": "20日结构低位", "line": "LOW20", "price": round(base_p * 0.93, 2), "status": "above", "rule": "DEMO", "distance_pct": 7.5}, "defense_src": "demo", "pin": {"short": 18.0 if grp == "单针" else 42.0, "long": 88.0 if grp == "单针" else 65.0}, "spark": {"close": [round(base_p * (1.0 + 0.004 * (k - 15)), 2) for k in range(30)], "yellow": [round(base_p * 0.96, 2)] * 30, "white": [round(base_p * 0.99, 2)] * 30}, "quote_asof": date, "kline_asof": date, "zg": {"ok": zg_ok, "reasons": [], "pass": {grp: zg_ok}, "fail": {}, "t1": [grp], "t2": []}, "zg_clean": zg_ok, "zg_tier": 1, "zg_strats": [grp], "zg_rank": idx, "zg_buy_hint": f"{grp}：示例买点参考", "score": {"base": round(88.0 - idx * 2.5, 1), "grade": "A"}, "mainline": {"g": "S" if idx <= 2 else "A", "st": "MAIN_UP", "lb": "主升", "k": "accel", "sn": rec["name"]}, "role": None}
        board_map[c6] = {"industry": rec["name"], "concepts": ["示例概念"], "ind": [rec["name"]], "ind_codes": [rec["code"]], "con": ["示例概念"], "con_codes": []}
        all_rows.append(row)
        grouped[grp].append(row)
        grouped["精选Top30"].append({**row, "group": "精选Top30"})
    groups_out = [{"key": g, "name": g, "count": len(grouped[g]), "clean_count": len(grouped[g]), "rows": grouped[g]} for g in GROUP_ORDER]
    gs, gf = _build_group_sigs_and_filters()
    return _selection_doc_envelope({"schema_version": "1.0.0", "document_type": "selection", "generated_at": f"{date} 15:00:00", "source": "tools/selection_engine.py --demo", "producer": "tools/selection_engine.py", "trade_date": date, "signal_date": date, "demo": True, "formula_tier": "public_classic", "slot_id": "default", "slot_name": "通用选股", "disclaimer": DISCLAIMER, "note": DISCLAIMER}, date, {"state": "空", "asof": date, "amv": 128600.0, "ma10": 134181.2, "pct": -1.24}, {"asof": date, "counts": {"S": 2, "A": 4, "B": 6, "C": 2, "D": 10}}, {"signal_date": date, "quote": date, "kline": date, "amv": date, "board": date}, [r["name"] for r in recs], ["示例概念"], gs, gf, board_map, "demo", groups_out, len(all_rows), len(all_rows), [])

def main(argv: Optional[Sequence[str]] = None) -> int:
    utf8_stdout()
    ap = argparse.ArgumentParser(description="公用版经典规则选股引擎与插槽运行器（纯 Python 标准库）")
    for flag, kw in (("--data-dir", {"default": str(DATA_DIR_DEFAULT)}), ("--panel-dir", {"default": None}), ("--out-dir", {"default": None}), ("--out", {"default": None}), ("--slot", {"default": ""}), ("--date", {"default": None}), ("--live", {"action": "store_true"}), ("--dry-run", {"action": "store_true"})):
        ap.add_argument(flag, **kw)
    args = ap.parse_args(argv)
    data_dir = Path(args.data_dir).expanduser().resolve()
    try:
        build_selection_snapshot(data_dir, Path(args.panel_dir).expanduser().resolve() if args.panel_dir else (data_dir / "panel"), out_path=Path(args.out).expanduser().resolve() if args.out else None, out_dir=Path(args.out_dir).expanduser().resolve() if args.out_dir else OUT_DIR_DEFAULT, slot=args.slot, asof=args.date, live=args.live, dry_run=args.dry_run)
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"[selection] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
