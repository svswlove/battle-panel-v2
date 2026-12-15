# -*- coding: utf-8 -*-
"""tools/selection_engine.py · 公用版经典规则选股引擎与插槽运行器（纯 Python 标准库）。

说明
----
1. 内置公用版经典规则公式（`tools/selection_public_core.py`，涵盖同日互斥去重的
   B1 四形态 / B2 / B3 / B4 / 单针双形态 / 标准 VAR1A..VAR6A 砖形图三档 / 动能 / 周B1，
   与 K 线副图 100% 同口径、0 绿砖、0 重叠）；
2. 支持插槽运行模式（`--slot public_classic` 或自定义 Python 公式 `--slot <id>`）：
   产物独立落盘到 `<out-dir>/selection/slot_<id>.json`，绝不触碰生产 `data/panel/selection_latest.json`。

用法
----
  python tools/selection_engine.py --data-dir D:\\mydata --panel-dir D:\\mydata\\panel
  python tools/selection_engine.py --slot public_classic
  python tools/selection_engine.py --slot my_custom --out-dir D:\\mydata\\panel_v2
  python tools/selection_engine.py --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import json
import os
import re
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.lib.indicators import yellow_white_lines  # noqa: E402
from tools import selection_public_core as pub  # noqa: E402

WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DATA_DIR_DEFAULT = Path(os.environ.get("PANEL_V2_DATA_DIR") or (WS / "data"))
OUT_DIR_DEFAULT = Path(os.environ.get("PANEL_V2_OUT_DIR") or (DATA_DIR_DEFAULT / "panel_v2"))

DISCLAIMER = "公用版经典规则选股引擎（B1/B2/B3/B4/单针/砖形图三档/动能/周B1，同日互斥去重、0 绿砖），仅供研究参考。"

A_SHARE_RE = re.compile(
    r"^(60[0135]|68[89])\d{3}\.SH$|^(00[0123]|30[01])\d{3}\.SZ$|^(43|83|87|88|92)\d{4}\.BJ$"
)
SLOT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
BAR_WINDOW = 500
SQL_LOOKBACK_DAYS = 600

GROUP_ORDER: Tuple[str, ...] = (
    "精选Top30", "B1", "B2", "B3", "B4", "单针", "动能", "砖形图", "周B1", "池内买点", "共振",
)

SELECTION_GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("精选Top30", ()),
    ("B1", ("B1_Y", "B1_W", "TOP_RES", "B1_Q")),
    ("B2", ("B2",)),
    ("B3", ("B3",)),
    ("B4", ("B4",)),
    ("单针", ("A_GOLD", "B_WHITE")),
    ("动能", ("MOM",)),
    ("砖形图", ("ZHU_P", "ZHU_O", "ZHU_W")),
    ("周B1", ("WEEK_B1",)),
    ("池内买点", ()),
    ("共振", ()),
)

SIG_META: Dict[str, Tuple[str, str, str]] = {
    "B1_Y": ("B1", "y", "B1·阳线转强（J<16 + RSI6 上行 + 收阳）"),
    "B1_W": ("B1", "w", "B1·低位整理（ENV_OK + J<16）"),
    "TOP_RES": ("B1", "r", "B1·砖首转强（砖型图首根走强 + J 低位）"),
    "B1_Q": ("B1", "q", "B1·吸筹回踩（倍量吸筹后缩量回踩）"),
    "B2": ("B2", "q", "B2 放量突破"),
    "B3": ("B3", "y", "B3 回踩缩量（B2 次日缩量企稳）"),
    "B4": ("B4", "w", "B4 温和承接（B2 次日温和量能企稳）"),
    "A_GOLD": ("针", "y", "黄金针（长短期 RSV 极值洗盘）"),
    "B_WHITE": ("针", "w", "白金针（高位持续承接洗盘）"),
    "MOM": ("动", "mo", "动能选股"),
    "ZHU_P": ("砖", "p", "砖形图·终极起爆（均线多头 + 3~12天动态横盘 + 反转确立）"),
    "ZHU_O": ("砖", "y", "砖形图·单日反包起爆（均线多头 + 昨日缩量下折 + 今日转强反包）"),
    "ZHU_W": ("砖", "w", "砖形图·反转确立（昨日绿砖 + 今日红砖力度≥66%）"),
    "WEEK_B1": ("周", "wk", "周线B1（每周五更新）"),
}

_SIG_TO_GROUP: Dict[str, str] = {}
for _gk, _scodes in SELECTION_GROUPS:
    for _sc in _scodes:
        _SIG_TO_GROUP[_sc] = _gk

_CORE_RESONANCE_GROUPS = frozenset(("B1", "B2", "B3", "B4", "砖形图", "单针", "周B1", "动能"))


def _now_str() -> str:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def _d8_to_iso(d8: str) -> str:
    s = str(d8 or "").strip().replace("-", "")[:8]
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else s


def _ro_connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def _read_json_opt(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)
    return path


def _badge_of(sig: str, custom_meta: Optional[Dict[str, Tuple[str, str, str]]] = None) -> Dict[str, str]:
    meta = (custom_meta or {}).get(sig) or SIG_META.get(sig)
    if meta:
        return {"label": str(meta[0]), "cls": str(meta[1]), "desc": str(meta[2])}
    return {"label": str(sig)[:6], "cls": "y", "desc": str(sig)}


def _round_opt(val: Any, nd: int = 1) -> Optional[float]:
    if val is None or not pub._is_num(val):
        return None
    return round(float(val), nd)


# ---------------------------------------------------------------- 公开兼容指标函数
def compute_kdj(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    n: int = 9,
) -> Tuple[List[float], List[float], List[float]]:
    """标准 KDJ(9, 3, 3) 计算（纯标准库）。"""
    m = len(closes)
    ks: List[float] = []
    ds: List[float] = []
    js: List[float] = []
    k = 50.0
    d = 50.0
    for i in range(m):
        lo_i = max(0, i - n + 1)
        hhv = max(highs[lo_i:i + 1])
        llv = min(lows[lo_i:i + 1])
        rsv = 50.0 if (hhv - llv) <= 1e-12 else (closes[i] - llv) / (hhv - llv) * 100.0
        k = (2.0 / 3.0) * k + (1.0 / 3.0) * rsv
        d = (2.0 / 3.0) * d + (1.0 / 3.0) * k
        j = 3.0 * k - 2.0 * d
        ks.append(k)
        ds.append(d)
        js.append(j)
    return ks, ds, js


def compute_brick_series(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    n: int = 4,
) -> List[float]:
    """标准通达信砖型图序列（VAR1A..VAR6A，与 K 线副图 calcBrick 同口径）。"""
    _ = n
    return pub.compute_brick_series(highs, lows, closes)


_ISO_WEEK_CACHE: Dict[str, Optional[Tuple[int, int]]] = {}
_WEEK_FRI_CACHE: Dict[Tuple[int, int], str] = {}


def _cached_iso_week(d8: str) -> Optional[Tuple[int, int]]:
    wk = _ISO_WEEK_CACHE.get(d8)
    if wk is not None or d8 in _ISO_WEEK_CACHE:
        return wk
    try:
        iso = dt.date(int(d8[:4]), int(d8[4:6]), int(d8[6:8])).isocalendar()
        wk = (int(iso[0]), int(iso[1]))
    except ValueError:
        wk = None
    _ISO_WEEK_CACHE[d8] = wk
    return wk


def _cached_week_friday(wk: Tuple[int, int]) -> str:
    fri = _WEEK_FRI_CACHE.get(wk)
    if fri is None:
        fri = dt.date.fromisocalendar(wk[0], wk[1], 5).strftime("%Y%m%d")
        _WEEK_FRI_CACHE[wk] = fri
    return fri


def aggregate_weekly_bars(bars: Sequence[Tuple[Any, ...]]) -> List[Tuple[str, float, float, float, float, float]]:
    """日线 `[(d8, o, h, l, c, v, ...)]` 按 ISO 周聚合为周线。"""
    weeks: List[Tuple[str, float, float, float, float, float]] = []
    cur_key: Optional[Tuple[int, int]] = None
    cur_d = ""
    o = h = l = c = v = 0.0
    for row in bars:
        d8, bo, bh, bl, bc, bv = str(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])
        wk = _cached_iso_week(d8)
        if wk is None:
            continue
        if wk != cur_key:
            if cur_key is not None:
                weeks.append((cur_d, o, h, l, c, v))
            cur_key = wk
            cur_d, o, h, l, c, v = d8, bo, bh, bl, bc, bv
        else:
            cur_d = d8
            h = max(h, bh)
            l = min(l, bl)
            c = bc
            v += bv
    if cur_key is not None:
        weeks.append((cur_d, o, h, l, c, v))
    return weeks


def aggregate_completed_weekly_bars(
    bars: Sequence[Tuple[Any, ...]], end_d8: str
) -> List[Tuple[str, float, float, float, float, float]]:
    """按 ISO 周聚合日线，并仅保留已完结周（该周周五 <= end_d8）。"""
    weeks = aggregate_weekly_bars(bars)
    if not weeks:
        return []
    cut = str(end_d8).replace("-", "")[:8]
    out: List[Tuple[str, float, float, float, float, float]] = []
    for w in weeks:
        wk = _cached_iso_week(w[0])
        if wk is None:
            continue
        if _cached_week_friday(wk) <= cut:
            out.append(w)
    return out


# ---------------------------------------------------------------- 单票公用经典公式评估
def evaluate_stock_signals(
    bars: Sequence[Tuple[Any, ...]],
    *,
    code: str = "",
    is_st: bool = False,
    is_mainline_leader: bool = False,
    float_shares: float = 0.0,
    is_watch: bool = False,
    has_earnings_ok: bool = True,
    amv_state: str = "",
    ml_info: Optional[Dict[str, Any]] = None,
    score_rec: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """对单只股票（升序 `[(d8, o, h, l, c, v)]` 或 7 元组含 `close_raw`）运行公用版经典公式。"""
    _ = (code, is_st, is_mainline_leader, is_watch, has_earnings_ok, amv_state, ml_info, score_rec)
    n_all = len(bars)
    if n_all < 25:
        return None

    dates_all = [str(b[0]) for b in bars]
    opens_all = [float(b[1]) for b in bars]
    highs_all = [float(b[2]) for b in bars]
    lows_all = [float(b[3]) for b in bars]
    closes_all = [float(b[4]) for b in bars]
    vols_all = [float(b[5]) for b in bars]
    closes_raw_all = [float(b[6]) if len(b) >= 7 and b[6] is not None else float(b[4]) for b in bars]

    if closes_all[-1] <= 0.0 or closes_all[-2] <= 0.0:
        return None

    weekly_tuple = None
    cur_mcap = (float_shares * closes_raw_all[-1] / 1e8) if float_shares > 0 else pub.NAN
    if n_all >= 550 and pub._gte(cur_mcap, 200.0):
        wk_bars = aggregate_completed_weekly_bars(bars, dates_all[-1])
        if len(wk_bars) >= 114:
            weekly_tuple = (
                [w[1] for w in wk_bars],
                [w[2] for w in wk_bars],
                [w[3] for w in wk_bars],
                [w[4] for w in wk_bars],
                [w[5] for w in wk_bars],
                [cur_mcap] * len(wk_bars),
            )

    if n_all > BAR_WINDOW:
        dates = dates_all[-BAR_WINDOW:]
        opens = opens_all[-BAR_WINDOW:]
        highs = highs_all[-BAR_WINDOW:]
        lows = lows_all[-BAR_WINDOW:]
        closes = closes_all[-BAR_WINDOW:]
        vols = vols_all[-BAR_WINDOW:]
        closes_raw = closes_raw_all[-BAR_WINDOW:]
    else:
        dates, opens, highs, lows, closes, vols, closes_raw = (
            dates_all, opens_all, highs_all, lows_all, closes_all, vols_all, closes_raw_all
        )

    n = len(closes)
    mcap_series = [
        (float_shares * cr / 1e8) if float_shares > 0 else pub.NAN
        for cr in closes_raw
    ]
    sigs, nd_short, nd_long, B = pub.eval_stock_last(
        opens, highs, lows, closes, vols, mcap_series, weekly_bars=weekly_tuple
    )
    if not sigs:
        return None

    return _pack_eval_result(
        dates=dates,
        highs=highs,
        lows=lows,
        closes=closes,
        closes_raw=closes_raw,
        vols=vols,
        sigs=sigs,
        nd_short=nd_short,
        nd_long=nd_long,
        st_now=B["ST_T1"][-1],
        j_now=B["J"][-1],
        sig_to_group=_SIG_TO_GROUP,
    )


def _pack_eval_result(
    *,
    dates: Sequence[str],
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    closes_raw: Sequence[float],
    vols: Sequence[float],
    sigs: List[str],
    nd_short: float,
    nd_long: float,
    st_now: float,
    j_now: float,
    sig_to_group: Dict[str, str],
    custom_hint: str = "",
) -> Dict[str, Any]:
    _ = highs
    n = len(closes)
    i = n - 1
    c_now, v_now = closes[i], vols[i]
    c_prev = closes[i - 1]
    pct = (c_now / c_prev - 1.0) * 100.0 if c_prev > 0 else 0.0
    vol5_prev = sum(vols[max(0, i - 5):i]) / float(max(1, min(5, i)))
    vol_ratio = (v_now / vol5_prev) if vol5_prev > 0 else 1.0
    mav_pct = ((c_now / st_now - 1.0) * 100.0) if (pub._is_num(st_now) and st_now > 0) else 0.0

    yellow, white = yellow_white_lines(closes)
    tail_start = max(0, n - 30)
    spark = {
        "close": [round(closes[k], 2) for k in range(tail_start, n)],
        "yellow": [None if yellow[k] is None else round(yellow[k], 2) for k in range(tail_start, n)],
        "white": [round(white[k], 2) for k in range(tail_start, n)],
    }

    def_low = min(lows[max(0, i - 20):i + 1])
    dist_pct = round((c_now / def_low - 1.0) * 100.0, 2) if def_low > 0 else 0.0

    groups_hit: List[str] = []
    for s in sigs:
        g = sig_to_group.get(s)
        if g and g not in groups_hit:
            groups_hit.append(g)

    prim = groups_hit[0] if groups_hit else (sigs[0] if sigs else "选股")
    buy_hint = custom_hint or (
        f"{prim}：距白线{mav_pct:+.1f}% · 量比{vol_ratio:.2f} · 20日防线 {def_low:.2f} (+{dist_pct:.1f}%)"
    )

    return {
        "sigs": sigs,
        "groups_hit": groups_hit,
        "pct": round(pct, 2),
        "close": round(c_now, 2),
        "close_raw": round(closes_raw[i], 2),
        "vol": v_now,
        "vol_ratio": round(vol_ratio, 2),
        "mav_pct": round(mav_pct, 2),
        "j": _round_opt(j_now, 1),
        "pin": {"short": _round_opt(nd_short, 1), "long": _round_opt(nd_long, 1)},
        "spark": spark,
        "defense": {
            "kind": "N型",
            "label": "20日结构低位",
            "line": "LOW20",
            "price": round(def_low, 2),
            "status": "above" if c_now >= def_low else "below",
            "rule": "近20日结构低点防守",
            "distance_pct": dist_pct,
        },
        "zg": {"ok": True, "reasons": [], "pass": {g: True for g in groups_hit}, "fail": {}, "t1": groups_hit, "t2": []},
        "zg_clean": True,
        "zg_tier": 1,
        "zg_strats": groups_hit,
        "zg_buy_hint": buy_hint,
        "kline_asof": _d8_to_iso(dates[-1]),
    }


# ---------------------------------------------------------------- 自定义 Python 插槽加载器
def _formula_helpers() -> Dict[str, Any]:
    return {
        "MA": pub.MA,
        "EMA": pub.EMA,
        "SMA": pub.SMA,
        "HHV": pub.HHV,
        "LLV": pub.LLV,
        "REF": pub.REF,
        "SUM": pub.SUM,
        "STD": pub.STD,
        "CROSS": pub.CROSS,
        "COUNT": pub.COUNT,
        "EVERY": pub.EVERY,
        "BARSLAST": pub.BARSLAST,
        "VALUEWHEN": pub.VALUEWHEN,
        "compute_brick_series": pub.compute_brick_series,
        "base_vars": pub.base_vars,
        "yellow_white_lines": yellow_white_lines,
    }


def _load_custom_formula(
    slot_id: str,
    out_dir: Path,
) -> Tuple[Callable[[Any, Dict[str, Any]], Any], Dict[str, Any]]:
    if not SLOT_ID_RE.fullmatch(slot_id) or slot_id in ("default", "public_classic"):
        raise ValueError(f"非法自定义插槽 ID：{slot_id!r}")
    formulas_dir = (out_dir / "selection" / "formulas").resolve()
    formula_path = (formulas_dir / f"{slot_id}.py").resolve()
    try:
        formula_path.relative_to(formulas_dir)
    except ValueError as exc:
        raise ValueError(f"公式路径越界：{slot_id!r}") from exc
    if not formula_path.is_file():
        raise FileNotFoundError(f"自定义公式脚本不存在：{formula_path}")

    mod_name = f"_panel_v2_sel_slot_{slot_id}"
    spec = importlib.util.spec_from_file_location(mod_name, formula_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载自定义公式：{formula_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fn = getattr(module, "evaluate", None)
    if not callable(fn):
        raise ValueError(f"公式脚本缺少可调用的 evaluate(bars, ctx)：{formula_path}")
    raw_meta = getattr(module, "SLOT_META", None)
    meta = dict(raw_meta) if isinstance(raw_meta, dict) else {}
    return fn, meta


def _normalize_custom_return(ret: Any, default_sig: str) -> Tuple[List[str], str]:
    if not ret:
        return [], ""
    hint = ""
    raw_sigs: Any = ret
    if isinstance(ret, dict):
        raw_sigs = ret.get("sigs") or ret.get("signals") or []
        hint = str(ret.get("hint") or "").strip()
    if raw_sigs is True:
        return [default_sig], hint
    if isinstance(raw_sigs, str):
        s = raw_sigs.strip()
        return ([s] if s else []), hint
    if isinstance(raw_sigs, (list, tuple, set)):
        out: List[str] = []
        for item in raw_sigs:
            s = str(item or "").strip()
            if s and s not in out:
                out.append(s)
        return out, hint
    return [], hint


def _fetch_live_bars_map(ts_codes: Sequence[str], log=print) -> Dict[str, Tuple[str, float, float, float, float, float, float]]:
    """盘中现算：延迟导入 eltdx 批量拉取当日实时快照，返回 {ts_code: (d8, o, h, l, c, vol, c_raw)}。"""
    try:
        from eltdx import TdxClient  # noqa: PLC0415
    except ImportError:
        log("[selection][live] 缺 eltdx，回退使用最新收盘 K 线")
        return {}
    today8 = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y%m%d")
    full_to_ts: Dict[str, str] = {}
    for ts in ts_codes:
        parts = str(ts).split(".")
        if len(parts) == 2 and len(parts[0]) == 6:
            full_to_ts[parts[1].lower() + parts[0]] = ts
    full_list = list(full_to_ts.keys())
    out: Dict[str, Tuple[str, float, float, float, float, float, float]] = {}
    try:
        with TdxClient(timeout=15, probe_hosts=False) as cli:
            for i in range(0, len(full_list), 80):
                batch = full_list[i:i + 80]
                try:
                    snaps = cli.quotes.get_snapshots(batch) or []
                except Exception:  # noqa: BLE001
                    continue
                for s in snaps:
                    fc = str(getattr(s, "full_code", "") or "").lower()
                    ts = full_to_ts.get(fc)
                    if not ts:
                        continue
                    last = float(getattr(s, "last_price", 0) or 0)
                    if last <= 0:
                        continue
                    op = float(getattr(s, "open_price", 0) or 0) or last
                    hi = float(getattr(s, "high_price", 0) or 0) or max(op, last)
                    lo = float(getattr(s, "low_price", 0) or 0) or min(op, last)
                    vol_h = float(getattr(s, "total_hand", 0) or 0)
                    out[ts] = (today8, op, hi, lo, last, vol_h * 100.0, last)
    except Exception as exc:  # noqa: BLE001
        log(f"[selection][live] eltdx 快照拉取异常（回退收盘口径）：{type(exc).__name__}: {exc}")
    return out


def _build_group_sigs_and_filters(
    sel_groups: Sequence[Tuple[str, Sequence[str]]] = SELECTION_GROUPS,
    custom_sig_meta: Optional[Dict[str, Tuple[str, str, str]]] = None,
) -> Tuple[Dict[str, List[Dict[str, str]]], Dict[str, List[Dict[str, Any]]]]:
    group_sigs_out: Dict[str, List[Dict[str, str]]] = {}
    for gkey, sig_codes in sel_groups:
        if not sig_codes:
            continue
        group_sigs_out[gkey] = [
            {"code": sc, **_badge_of(sc, custom_sig_meta)} for sc in sig_codes
        ]
    group_filters_out: Dict[str, List[Dict[str, Any]]] = {
        "B1": [{"type": "kdj_ma", "label": "KDJ与均线"}],
        "B2": [{"type": "kdj_ma", "label": "KDJ与均线"}],
        "B3": [{"type": "kdj_ma", "label": "KDJ与均线"}],
        "B4": [{"type": "kdj_ma", "label": "KDJ与均线"}],
        "单针": [
            {"type": "kdj_ma", "label": "KDJ与均线"},
            {"type": "pin_rsv", "label": "长短期", "defaults": {"long_min": 80, "short_max": 30}},
        ],
        "动能": [{"type": "kdj_ma", "label": "KDJ与均线"}],
    }
    return group_sigs_out, group_filters_out


def build_selection_snapshot(
    data_dir: Path,
    panel_dir: Optional[Path] = None,
    *,
    out_path: Optional[Path] = None,
    out_dir: Optional[Path] = None,
    slot: str = "",
    asof: Optional[str] = None,
    live: bool = False,
    dry_run: bool = False,
    log=print,
) -> Dict[str, Any]:
    """扫描 `track_pool.db` 生成与 `selection_latest.json` 完全同构的选股快照。

    `slot` 语义：
      - `""`：默认独立部署模式，运行公用版经典公式，输出到 `<panel-dir>/selection_latest.json`（或 `--out`）；
      - `"public_classic"`：公用版插槽，输出到 `<out-dir>/selection/slot_public_classic.json`；
      - `"<custom_id>"`：加载 `<out-dir>/selection/formulas/<custom_id>.py` 并输出到 `slot_<custom_id>.json`。
    """
    t0 = time.time()
    ddir = Path(data_dir).expanduser().resolve()
    pdir = Path(panel_dir).expanduser().resolve() if panel_dir else (ddir / "panel")
    odir = Path(out_dir).expanduser().resolve() if out_dir else (ddir / "panel_v2")
    slot_key = str(slot or "").strip()

    is_custom_slot = bool(slot_key and slot_key != "public_classic")
    if slot_key:
        if not SLOT_ID_RE.fullmatch(slot_key) or slot_key == "default":
            raise ValueError(f"非法插槽 ID：{slot_key!r}")
        target = Path(out_path).expanduser().resolve() if out_path else (odir / "selection" / f"slot_{slot_key}.json")
    else:
        default_name = "selection_live.json" if live else "selection_latest.json"
        target = Path(out_path).expanduser().resolve() if out_path else (pdir / default_name)

    track_db = ddir / "track_pool.db"
    if not track_db.is_file():
        raise FileNotFoundError(f"track_pool.db 不存在：{track_db}")

    custom_fn: Optional[Callable[[Any, Dict[str, Any]], Any]] = None
    custom_meta: Dict[str, Any] = {}
    custom_sig_meta: Dict[str, Tuple[str, str, str]] = {}
    slot_name = "通用选股" if slot_key == "public_classic" else ("通用选股" if not slot_key else slot_key)
    slot_desc = DISCLAIMER

    if is_custom_slot:
        custom_fn, custom_meta = _load_custom_formula(slot_key, odir)
        cfg_doc = _read_json_opt(odir / "selection" / "slots_config.json")
        for it in (cfg_doc.get("slots") or []):
            if isinstance(it, dict) and str(it.get("id") or "") == slot_key:
                if it.get("name"):
                    slot_name = str(it["name"])
                if it.get("desc"):
                    slot_desc = str(it["desc"])
                break
        if custom_meta.get("name") and slot_name == slot_key:
            slot_name = str(custom_meta["name"])
        if custom_meta.get("desc") and slot_desc == DISCLAIMER:
            slot_desc = str(custom_meta["desc"])
        raw_sm = custom_meta.get("sig_meta")
        if isinstance(raw_sm, dict):
            for sk, sv in raw_sm.items():
                if isinstance(sv, (list, tuple)) and len(sv) >= 3:
                    custom_sig_meta[str(sk)] = (str(sv[0]), str(sv[1]), str(sv[2]))

    # 1. 读可选上游元数据
    names_raw = _read_json_opt(ddir / "stock_names.json")
    names_map: Dict[str, str] = {}
    src_names = names_raw.get("names") if isinstance(names_raw.get("names"), dict) else names_raw
    if isinstance(src_names, dict):
        for k, v in src_names.items():
            names_map[str(k).split(".")[0].zfill(6)] = str(v)

    regime_doc = _read_json_opt(pdir / "amv_regime_latest.json")
    amv_state = str(regime_doc.get("state") or "")
    ml_doc = _read_json_opt(pdir / "amv_mainline_v3_latest.json")
    if not ml_doc:
        ml_doc = _read_json_opt(pdir / "amv_mainline_latest.json")
    if not amv_state:
        amv_state = str(((ml_doc.get("meta") or {}).get("amv_regime") or {}).get("state") or "")
    score_doc = _read_json_opt(odir / "score" / "latest.json")
    if not score_doc:
        score_doc = _read_json_opt(ddir / "panel_v2" / "score" / "latest.json")
    wl_doc = _read_json_opt(pdir / "watchlist.json")

    wl_codes = {
        str(it.get("code") or "").split(".")[0].zfill(6)
        for it in (wl_doc.get("items") or [])
        if isinstance(it, dict) and str(it.get("kind") or "stock") == "stock" and it.get("code")
    }
    score_by_c6: Dict[str, Dict[str, Any]] = {}
    for r in (score_doc.get("rows") or []):
        if isinstance(r, dict):
            raw_c = r.get("code") or r.get("code6") or r.get("ts_code")
            if raw_c:
                score_by_c6[str(raw_c).split(".")[0].zfill(6)] = r

    ml_summary: Dict[str, Dict[str, Any]] = ml_doc.get("stock_summary") if isinstance(ml_doc.get("stock_summary"), dict) else {}
    ml_by_code: Dict[str, Dict[str, Any]] = ml_doc.get("by_code") if isinstance(ml_doc.get("by_code"), dict) else {}
    board_regime_map: Dict[str, str] = {}
    for bkey, brec in ml_by_code.items():
        if isinstance(brec, dict) and brec.get("amv_state"):
            st_s = str(brec["amv_state"])
            board_regime_map[str(bkey)] = st_s
            board_regime_map[str(bkey).split(".")[0]] = st_s

    # 2. 读行业/概念映射
    sector_by_c6: Dict[str, Dict[str, str]] = {}
    concepts_by_c6: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    ind_names: set = set()
    con_names: set = set()
    ths_db = ddir / "ths_board.db"
    if ths_db.is_file():
        con_t = _ro_connect(ths_db)
        try:
            tbls = {r[0] for r in con_t.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "board" in tbls and "board_member" in tbls:
                for stk, bc, bn in con_t.execute(
                    "SELECT m.stock, b.code, b.name FROM board_member m JOIN board b ON b.code=m.board_code WHERE COALESCE(b.sw_level, 2)=2"
                ):
                    c6 = str(stk).split(".")[0].zfill(6)
                    bcs = str(bc)
                    reg = board_regime_map.get(bcs) or board_regime_map.get(bcs.split(".")[0]) or ""
                    sector_by_c6.setdefault(c6, {"code": bcs, "name": str(bn), "regime": reg})
                    ind_names.add(str(bn))
            if "concept" in tbls and "concept_member" in tbls:
                for stk, cc, cn in con_t.execute(
                    "SELECT m.stock, c.code, c.name FROM concept_member m JOIN concept c ON c.code=m.concept_code"
                ):
                    c6 = str(stk).split(".")[0].zfill(6)
                    concepts_by_c6[c6].append((str(cc), str(cn)))
                    con_names.add(str(cn))
        finally:
            con_t.close()

    # 3. 读 kline、float_anchor 及可选 factor
    con_k = _ro_connect(track_db)
    try:
        tbls_k = {r[0] for r in con_k.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        has_factor = "factor" in tbls_k

        float_map: Dict[str, float] = {}
        if "float_anchor" in tbls_k:
            fa_cols = {r[1] for r in con_k.execute("PRAGMA table_info(float_anchor)")}
            fa_key = "ts_code" if "ts_code" in fa_cols else ("code" if "code" in fa_cols else None)
            if fa_key and "float_shares" in fa_cols:
                for c, sh in con_k.execute(f"SELECT {fa_key}, float_shares FROM float_anchor"):
                    if sh is not None and float(sh) > 0:
                        float_map[str(c).split(".")[0].zfill(6)] = float(sh)

        asof8 = str(asof).replace("-", "")[:8] if asof else None
        if asof8:
            d_rows = [r[0] for r in con_k.execute(
                "SELECT DISTINCT trade_date FROM kline WHERE trade_date<=? ORDER BY trade_date DESC LIMIT ?",
                (asof8, SQL_LOOKBACK_DAYS),
            )]
        else:
            d_rows = [r[0] for r in con_k.execute(
                "SELECT DISTINCT trade_date FROM kline ORDER BY trade_date DESC LIMIT ?",
                (SQL_LOOKBACK_DAYS,),
            )]
        if not d_rows:
            raise RuntimeError("track_pool.db::kline 无可用交易日")
        min_d8 = min(d_rows)
        max_d8 = max(d_rows)
        signal_date = _d8_to_iso(max_d8)

        bars_by_ts: Dict[str, List[Tuple[str, float, float, float, float, float, float]]] = defaultdict(list)
        if has_factor:
            sql = (
                "SELECT k.ts_code, k.trade_date, k.open, k.high, k.low, k.close, k.vol, "
                "f.qfq_scale, f.qfq_offset FROM kline k "
                "LEFT JOIN factor f ON f.ts_code=k.ts_code AND f.trade_date=k.trade_date "
                "WHERE k.trade_date>=? AND k.trade_date<=? ORDER BY k.ts_code, k.trade_date"
            )
            for ts, td, o, h, l, c, v, sc, off in con_k.execute(sql, (min_d8, max_d8)):
                ts_s = str(ts)
                if not A_SHARE_RE.match(ts_s) or c is None or v is None:
                    continue
                c_raw = float(c)
                s = 1.0 if sc is None else float(sc)
                b = 0.0 if off is None else float(off)
                o_f = (float(o) if o is not None else c_raw) * s + b
                h_f = (float(h) if h is not None else c_raw) * s + b
                l_f = (float(l) if l is not None else c_raw) * s + b
                c_f = c_raw * s + b
                bars_by_ts[ts_s].append((str(td), o_f, h_f, l_f, c_f, float(v), c_raw))
        else:
            sql = (
                "SELECT ts_code, trade_date, open, high, low, close, vol FROM kline "
                "WHERE trade_date>=? AND trade_date<=? ORDER BY ts_code, trade_date"
            )
            for ts, td, o, h, l, c, v in con_k.execute(sql, (min_d8, max_d8)):
                ts_s = str(ts)
                if not A_SHARE_RE.match(ts_s) or c is None or v is None:
                    continue
                c_f = float(c)
                bars_by_ts[ts_s].append((
                    str(td),
                    float(o) if o is not None else c_f,
                    float(h) if h is not None else c_f,
                    float(l) if l is not None else c_f,
                    c_f,
                    float(v),
                    c_f,
                ))
    finally:
        con_k.close()

    live_bars: Dict[str, Tuple[str, float, float, float, float, float, float]] = {}
    today_iso = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d")
    if live:
        live_bars = _fetch_live_bars_map(list(bars_by_ts.keys()), log=log)
        signal_date = today_iso

    # 4. 20 日相对收益基准
    ret20_map: Dict[str, float] = {}
    u40_rets: List[float] = []
    all_rets: List[float] = []
    for ts_code, bars in bars_by_ts.items():
        if len(bars) >= 21 and bars[-21][4] > 0 and bars[-1][4] > 0:
            r20 = (bars[-1][4] / bars[-21][4] - 1.0) * 100.0
            ret20_map[ts_code] = r20
            if not ts_code.endswith(".BJ"):
                all_rets.append(r20)
                sh = float_map.get(ts_code.split(".")[0].zfill(6), 0.0)
                if sh > 0 and (bars[-1][6] * sh / 1e8) >= 40.0:
                    u40_rets.append(r20)
    bench_pool = u40_rets if u40_rets else all_rets
    bench_ret20 = (sum(bench_pool) / len(bench_pool)) if bench_pool else 0.0

    # 分组表：公用经典版 vs 自定义 Python 插槽
    if is_custom_slot:
        raw_groups = custom_meta.get("groups")
        custom_sel_groups: List[Tuple[str, Tuple[str, ...]]] = []
        custom_sig_to_grp: Dict[str, str] = {}
        if isinstance(raw_groups, (list, tuple)) and raw_groups:
            for item in raw_groups:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    gk = str(item[0])
                    sc_tup = tuple(str(x) for x in (item[1] or ()))
                    custom_sel_groups.append((gk, sc_tup))
                    for sc in sc_tup:
                        custom_sig_to_grp[sc] = gk
        if not custom_sel_groups:
            default_grp = slot_name or slot_key
            default_sig = slot_key.upper()
            custom_sel_groups = [(default_grp, (default_sig,))]
            custom_sig_to_grp[default_sig] = default_grp
            custom_sig_meta.setdefault(default_sig, (default_grp[:4], "y", slot_desc))
        active_group_order = [g for g, _ in custom_sel_groups]
        active_sel_groups = list(custom_sel_groups)
        active_sig_to_grp = custom_sig_to_grp
        helpers = _formula_helpers()
    else:
        active_group_order = list(GROUP_ORDER)
        active_sel_groups = list(SELECTION_GROUPS)
        active_sig_to_grp = dict(_SIG_TO_GROUP)
        helpers = {}

    grouped: Dict[str, List[Dict[str, Any]]] = {g: [] for g in active_group_order}
    all_hits: List[Dict[str, Any]] = []
    board_map: Dict[str, Dict[str, Any]] = {}
    top30_cands: List[Tuple[float, str, Dict[str, Any]]] = []
    warnings: List[str] = []
    custom_errors = 0
    evaluated_cnt = 0

    for ts_code, bars in sorted(bars_by_ts.items()):
        c6 = ts_code.split(".")[0].zfill(6)
        sc_rec = score_by_c6.get(c6)
        nm = names_map.get(c6) or str((sc_rec or {}).get("name") or "").strip() or c6
        nm_clean = nm.replace(" ", "").upper()
        is_st = nm_clean.startswith(("ST", "*ST")) or ("ST" in nm_clean)
        ml_info = ml_summary.get(c6) or {}
        sh = float_map.get(c6, 0.0)
        is_watch = c6 in wl_codes

        eval_bars = bars
        lb = live_bars.get(ts_code)
        if lb is not None and bars:
            if bars[-1][0] == lb[0]:
                eval_bars = list(bars[:-1]) + [lb]
            else:
                eval_bars = list(bars) + [lb]

        # 仅评估最新交易日有 K 线的标的（避免长期停牌股混入）
        if not live and eval_bars and eval_bars[-1][0] != max_d8:
            continue

        if is_custom_slot and custom_fn is not None:
            if len(eval_bars) < 25 or eval_bars[-1][4] <= 0 or eval_bars[-2][4] <= 0:
                continue
            evaluated_cnt += 1
            win_bars = eval_bars[-BAR_WINDOW:] if len(eval_bars) > BAR_WINDOW else eval_bars
            bars_6 = [(b[0], b[1], b[2], b[3], b[4], b[5]) for b in win_bars]
            closes_w = [b[4] for b in win_bars]
            highs_w = [b[2] for b in win_bars]
            lows_w = [b[3] for b in win_bars]
            vols_w = [b[5] for b in win_bars]
            closes_raw_w = [b[6] for b in win_bars]
            c_prev = closes_w[-2]
            pct_now = (closes_w[-1] / c_prev - 1.0) * 100.0 if c_prev > 0 else 0.0
            vol5_p = sum(vols_w[-6:-1]) / 5.0 if len(vols_w) >= 6 else (sum(vols_w[:-1]) / max(1, len(vols_w) - 1))
            vr_now = (vols_w[-1] / vol5_p) if vol5_p > 0 else 1.0
            mcap_now = (closes_raw_w[-1] * sh / 1e8) if sh > 0 else None
            ctx_arg = {
                "code": ts_code,
                "code6": c6,
                "name": nm,
                "is_st": is_st,
                "float_shares": sh,
                "mcap_yi": round(mcap_now, 2) if mcap_now is not None else None,
                "pct": round(pct_now, 2),
                "vol_ratio": round(vr_now, 2),
                "helpers": helpers,
            }
            try:
                ret = custom_fn(bars_6, ctx_arg)
            except Exception as exc:  # noqa: BLE001
                custom_errors += 1
                if len(warnings) < 5:
                    warnings.append(f"{ts_code}: {type(exc).__name__}: {exc}")
                continue
            default_sig = active_sel_groups[0][1][0] if active_sel_groups[0][1] else slot_key.upper()
            sigs, custom_hint = _normalize_custom_return(ret, default_sig)
            if not sigs:
                continue
            for sc in sigs:
                if sc not in active_sig_to_grp:
                    g0 = active_group_order[0]
                    active_sig_to_grp[sc] = g0
                    if sc not in custom_sig_meta:
                        custom_sig_meta[sc] = (sc[:4], "y", f"{slot_name} · {sc}")
            _, _, js_w = compute_kdj(highs_w, lows_w, closes_w)
            _, white_w = yellow_white_lines(closes_w)
            ev = _pack_eval_result(
                dates=[b[0] for b in win_bars],
                highs=highs_w,
                lows=lows_w,
                closes=closes_w,
                closes_raw=closes_raw_w,
                vols=vols_w,
                sigs=sigs,
                nd_short=pub.NAN,
                nd_long=pub.NAN,
                st_now=white_w[-1] if white_w else pub.NAN,
                j_now=js_w[-1] if js_w else pub.NAN,
                sig_to_group=active_sig_to_grp,
                custom_hint=custom_hint,
            )
        else:
            ev = evaluate_stock_signals(
                eval_bars,
                code=ts_code,
                is_st=is_st,
                float_shares=sh,
                is_watch=is_watch,
                amv_state=amv_state,
                ml_info=ml_info,
                score_rec=sc_rec,
            )
            if ev is None:
                continue

        mcap_yi = round((ev["close_raw"] * sh) / 1e8, 1) if sh > 0 else None
        turnover_pct = round((ev["vol"] / sh) * 100.0, 2) if (sh > 0 and ev["vol"] > 0) else None
        rs_20d = round(ret20_map[ts_code] - bench_ret20, 2) if ts_code in ret20_map else None
        rs_ok = (rs_20d >= 0.0) if rs_20d is not None else None
        sec = sector_by_c6.get(c6) or {"code": "", "name": "", "regime": ""}

        sc_clean = (sc_rec or {}).get("score_clean_v6")
        sc_raw = sc_clean if sc_clean is not None else (sc_rec or {}).get("score")
        sc_val = float(sc_raw) if sc_raw is not None else 50.0
        sc_grade = str((sc_rec or {}).get("grade_clean_v6") or (sc_rec or {}).get("grade") or "B")

        con_pairs = concepts_by_c6.get(c6, [])[:8]
        con_obj: Optional[Dict[str, Any]] = None
        if ml_info.get("best_ml_level") == "CONCEPT" and ml_info.get("best_ml_name"):
            cn_main = str(ml_info["best_ml_name"])
            ml_c_rec = ml_by_code.get(str(ml_info.get("best_ml_code") or "")) or {}
            con_obj = {
                "n": cn_main,
                "src": "ml",
                "g": ml_info.get("best_ml_grade") or "",
                "d5": ml_c_rec.get("d5_pp"),
                "m": ml_c_rec.get("n_members"),
                "more": [cn for _, cn in con_pairs if cn != cn_main][:4],
            }
        elif con_pairs:
            con_obj = {
                "n": con_pairs[0][1],
                "src": "hot",
                "more": [cn for _, cn in con_pairs[1:5]],
            }

        badges = [_badge_of(s, custom_sig_meta) for s in ev["sigs"]]
        row_base: Dict[str, Any] = {
            "code": ts_code,
            "code6": c6,
            "name": nm,
            "badges": badges,
            "badge": badges[0],
            "sig": ev["sigs"][0],
            "sector": sec,
            "concept": con_obj,
            "pct": ev["pct"],
            "turnover": turnover_pct,
            "vol_ratio": ev["vol_ratio"],
            "mav_pct": ev["mav_pct"],
            "j": ev["j"],
            "rs_u40_20d": rs_20d,
            "rs_u40_ok": rs_ok,
            "mcap_yi": mcap_yi,
            "mcap_src": "anchor" if mcap_yi is not None else "none",
            "flow_yi": None,
            "defense": ev["defense"],
            "defense_src": "custom_python" if is_custom_slot else "public_classic",
            "pin": ev["pin"],
            "spark": ev["spark"],
            "quote_asof": signal_date,
            "kline_asof": ev["kline_asof"],
            "zg": ev["zg"],
            "zg_clean": True,
            "zg_tier": 1,
            "zg_strats": ev["zg_strats"],
            "zg_buy_hint": ev["zg_buy_hint"],
            "score": {"base": round(sc_val, 2), "grade": sc_grade},
            "mainline": {
                "g": ml_info.get("best_ml_grade") or "D",
                "st": ml_info.get("best_ml_state") or "NON_MAINLINE",
                "lb": ml_info.get("best_ml_label") or "",
                "k": ml_info.get("best_ml_key") or "",
                "sn": ml_info.get("best_ml_name") or sec.get("name") or "",
                "c": bool(ml_info.get("any_broken_c")),
                "cn": list(ml_info.get("broken_c_names") or []),
            } if ml_info else None,
            "role": {
                "k": ml_info.get("role_key") or "",
                "lb": ml_info.get("role_label") or "",
                "sn": ml_info.get("role_sector_name") or "",
                "rs": ml_info.get("role_reason") or "",
            } if ml_info.get("role_key") else None,
        }

        sec_nm = sec.get("name") or ""
        sec_cd = sec.get("code") or ""
        board_map[c6] = {
            "industry": sec_nm,
            "concepts": [cn for _, cn in con_pairs],
            "ind": [sec_nm] if sec_nm else [],
            "ind_codes": [sec_cd] if sec_cd else [],
            "con": [cn for _, cn in con_pairs],
            "con_codes": [cc for cc, _ in con_pairs],
        }

        all_hits.append(row_base)

        hit_groups_seen: List[str] = []
        for s in ev["sigs"]:
            g_name = active_sig_to_grp.get(s)
            if not g_name or g_name not in grouped:
                continue
            r_copy = dict(row_base)
            r_copy["group"] = g_name
            r_copy["sig"] = s
            r_copy["badge"] = _badge_of(s, custom_sig_meta)
            grouped[g_name].append(r_copy)
            if g_name not in hit_groups_seen:
                hit_groups_seen.append(g_name)

        if not is_custom_slot:
            core_groups = [g for g in hit_groups_seen if g in _CORE_RESONANCE_GROUPS]
            if len(core_groups) >= 2:
                r_res = dict(row_base)
                r_res["group"] = "共振"
                grouped["共振"].append(r_res)

            if is_watch:
                r_pool = dict(row_base)
                r_pool["group"] = "池内买点"
                grouped["池内买点"].append(r_pool)

            if not ts_code.endswith(".BJ") and not is_st and (mcap_yi is None or mcap_yi >= 40.0):
                ml_g = str((sc_rec or {}).get("ml_grade") or ml_info.get("best_ml_grade") or "")
                if ml_g != "C":
                    rank_key = (
                        sc_val
                        + (100.0 if sc_grade in ("S", "A") else 0.0)
                        + (10.0 if ml_g in ("S", "A") else 0.0)
                        + (8.0 if len(core_groups) >= 2 else 0.0)
                    )
                    top30_cands.append((rank_key, ts_code, row_base))

    if is_custom_slot and evaluated_cnt > 10 and custom_errors > evaluated_cnt * 0.5:
        raise RuntimeError(f"自定义公式在超过一半标的上抛错（{custom_errors}/{evaluated_cnt}）：{warnings[:2]}")

    if not is_custom_slot:
        top30_cands.sort(key=lambda x: (-x[0], x[1]))
        for idx, (_rk, _ts, rb) in enumerate(top30_cands[:30], 1):
            rc = dict(rb)
            rc["group"] = "精选Top30"
            rc["zg_rank"] = idx
            grouped["精选Top30"].append(rc)

    def _grp_key(r: Dict[str, Any]) -> Tuple[int, float]:
        ml_g = ((r.get("mainline") or {}).get("g") or "D")
        ml_bonus = 2 if ml_g == "S" else (1 if ml_g == "A" else 0)
        return (ml_bonus, float((r.get("score") or {}).get("base") or 0.0))

    for g_name, g_rows in grouped.items():
        if g_name != "精选Top30":
            g_rows.sort(key=_grp_key, reverse=True)
            for idx, r in enumerate(g_rows, 1):
                r["zg_rank"] = idx

    groups_out = [
        {"key": g, "name": g, "count": len(grouped[g]), "clean_count": len(grouped[g]), "rows": grouped[g]}
        for g in active_group_order
    ]

    formula_tier = f"custom_python:{slot_key}" if is_custom_slot else "public_classic"
    meta_doc: Dict[str, Any] = {
        "schema_version": "1.0.0",
        "document_type": "selection",
        "generated_at": _now_str(),
        "source": "tools/selection_engine.py" + (f" --slot {slot_key}" if slot_key else "") + (" --live" if live else ""),
        "producer": "tools/selection_engine.py",
        "trade_date": signal_date,
        "signal_date": signal_date,
        "formula_tier": formula_tier,
        "slot_id": slot_key or "default",
        "slot_name": slot_name,
        "slot_kind": "custom_python" if is_custom_slot else ("builtin_public" if slot_key == "public_classic" else "default"),
        "disclaimer": slot_desc,
        "note": slot_desc,
    }
    if live:
        meta_doc["mode"] = "intraday"

    group_sigs_out, group_filters_out = _build_group_sigs_and_filters(active_sel_groups, custom_sig_meta)

    doc: Dict[str, Any] = {
        "meta": meta_doc,
        "date": signal_date,
        "amv_regime": {
            "state": amv_state,
            "asof": regime_doc.get("date") or signal_date,
            "amv": regime_doc.get("amv"),
            "ma10": regime_doc.get("ma10"),
            "pct": regime_doc.get("pct"),
        },
        "mainline_meta": {
            "asof": (ml_doc.get("meta") or {}).get("asof") or "",
            "counts": (ml_doc.get("meta") or {}).get("counts") or {},
        },
        "leader_pullback_watch": {"amv_state": amv_state, "count": 0, "rows": []},
        "asof": {
            "signal_date": signal_date, "quote": signal_date, "kline": signal_date,
            "amv": regime_doc.get("date") or "", "board": signal_date,
        },
        "filters": {"mcap_min": None, "mcap_max": None},
        "filter_options": {
            "industries": sorted(ind_names),
            "concepts": sorted(con_names)[:100],
            "ma": {"jMax": 13, "shortOverLong": 0.995, "closeOverLong": 0.995},
            "defaults": {"zgClean": True},
        },
        "group_sigs": group_sigs_out,
        "group_filters": group_filters_out,
        "board_map": board_map,
        "hot_concepts": {
            "asof": signal_date, "window_days": 5, "level": "CONCEPT",
            "rule": formula_tier, "boards": [], "stocks": {},
        },
        "stats": {
            "hits": len(all_hits),
            "groups": len(groups_out),
            "scored": len(grouped.get("精选Top30") or all_hits),
        },
        "warnings": warnings,
        "score_warn": [],
        "groups": groups_out,
    }

    if not dry_run:
        _atomic_write_json(target, doc)

    summary_parts = [f"{g['key']}={g['count']}" for g in groups_out[:8]]
    log(
        f"[selection] 完成（{time.time() - t0:.2f}s）：slot={slot_key or 'default'} date={signal_date} "
        f"hits={len(all_hits)} {' '.join(summary_parts)} dry_run={dry_run}"
    )
    return doc


def build_demo_selection_payload(
    date: str, recs: Sequence[Dict[str, Any]], book: Dict[str, List[Dict[str, str]]]
) -> Dict[str, Any]:
    """供 `seed_demo.py` 调用：生成与 `selection_latest.json` 完全同构的 DEMO 选股快照。"""
    asof = f"{date} 15:00:00"
    sample_specs = [
        ("B1", "B1_Y", 0, 0, 1.25, 0.72, 6.4, True),
        ("B1", "B1_W", 1, 0, -0.65, 0.81, 9.2, True),
        ("B2", "B2", 2, 0, 4.60, 1.65, 28.5, True),
        ("B3", "B3", 3, 0, 1.90, 0.82, 41.0, True),
        ("砖形图", "ZHU_P", 4, 0, 2.35, 1.18, 22.1, True),
        ("单针", "A_GOLD", 5, 0, 0.45, 0.88, 15.8, True),
    ]
    grouped: Dict[str, List[Dict[str, Any]]] = {g: [] for g in GROUP_ORDER}
    all_rows: List[Dict[str, Any]] = []
    board_map: Dict[str, Dict[str, Any]] = {}
    group_sigs_out, group_filters_out = _build_group_sigs_and_filters()

    for idx, (grp, sig, r_idx, m_idx, pct, vr, j_val, zg_ok) in enumerate(sample_specs, 1):
        rec = recs[r_idx % len(recs)]
        m = book[rec["code"]][m_idx % len(book[rec["code"]])]
        c6 = m["ticker"]
        ts = f"{c6}.SH"
        base_p = 14.0 + idx * 1.5
        spark = {
            "close": [round(base_p * (1.0 + 0.004 * (k - 15)), 2) for k in range(30)],
            "yellow": [round(base_p * 0.96, 2) for _ in range(30)],
            "white": [round(base_p * 0.99, 2) for _ in range(30)],
        }
        badge = _badge_of(sig)
        row = {
            "code": ts, "code6": c6, "name": m["name"],
            "badges": [badge], "badge": badge, "sig": sig, "group": grp,
            "sector": {"code": rec["code"], "name": rec["name"], "regime": rec["state"]},
            "concept": {"n": "示例概念", "src": "ml", "g": "S" if idx <= 2 else "A", "more": []},
            "pct": pct, "turnover": round(2.4 + idx * 0.6, 2), "vol_ratio": vr, "mav_pct": 0.8, "j": j_val,
            "rs_u40_20d": round(6.5 - idx * 0.9, 1), "rs_u40_ok": True,
            "mcap_yi": round(65.0 + idx * 12.0, 1), "mcap_src": "demo", "flow_yi": None,
            "defense": {
                "kind": "N型", "label": "20日结构低位", "line": "LOW20",
                "price": round(base_p * 0.93, 2), "status": "above", "rule": "DEMO", "distance_pct": 7.5,
            },
            "defense_src": "demo",
            "pin": {"short": 18.0 if grp == "单针" else 42.0, "long": 88.0 if grp == "单针" else 65.0},
            "spark": spark,
            "quote_asof": date, "kline_asof": date,
            "zg": {"ok": zg_ok, "reasons": [], "pass": {grp: zg_ok}, "fail": {}, "t1": [grp], "t2": []},
            "zg_clean": zg_ok, "zg_tier": 1, "zg_strats": [grp], "zg_rank": idx,
            "zg_buy_hint": f"{grp}：示例买点参考",
            "score": {"base": round(88.0 - idx * 2.5, 1), "grade": "A"},
            "mainline": {"g": "S" if idx <= 2 else "A", "st": "MAIN_UP", "lb": "主升", "k": "accel", "sn": rec["name"]},
            "role": None,
        }
        board_map[c6] = {
            "industry": rec["name"], "concepts": ["示例概念"],
            "ind": [rec["name"]], "ind_codes": [rec["code"]], "con": ["示例概念"], "con_codes": [],
        }
        all_rows.append(row)
        grouped[grp].append(row)
        r_top = dict(row)
        r_top["group"] = "精选Top30"
        grouped["精选Top30"].append(r_top)

    groups_out = [{"key": g, "name": g, "count": len(grouped[g]), "clean_count": len(grouped[g]), "rows": grouped[g]} for g in GROUP_ORDER]
    return {
        "meta": {
            "schema_version": "1.0.0", "document_type": "selection", "generated_at": asof,
            "source": "tools/selection_engine.py --demo", "producer": "tools/selection_engine.py",
            "trade_date": date, "signal_date": date, "demo": True,
            "formula_tier": "public_classic", "slot_id": "default", "slot_name": "通用选股",
            "disclaimer": DISCLAIMER, "note": DISCLAIMER,
        },
        "date": date,
        "amv_regime": {"state": "空", "asof": date, "amv": 128600.0, "ma10": 134181.2, "pct": -1.24},
        "mainline_meta": {"asof": date, "counts": {"S": 2, "A": 4, "B": 6, "C": 2, "D": 10}},
        "leader_pullback_watch": {"amv_state": "空", "count": 0, "rows": []},
        "asof": {"signal_date": date, "quote": date, "kline": date, "amv": date, "board": date},
        "filters": {"mcap_min": None, "mcap_max": None},
        "filter_options": {
            "industries": [r["name"] for r in recs],
            "concepts": ["示例概念"],
            "ma": {"jMax": 13, "shortOverLong": 0.995, "closeOverLong": 0.995},
            "defaults": {"zgClean": True},
        },
        "group_sigs": group_sigs_out,
        "group_filters": group_filters_out,
        "board_map": board_map,
        "hot_concepts": {"asof": date, "window_days": 5, "level": "CONCEPT", "rule": "demo", "boards": [], "stocks": {}},
        "stats": {"hits": len(all_rows), "groups": len(groups_out), "scored": len(all_rows)},
        "warnings": [], "score_warn": [], "groups": groups_out,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="公用版经典规则选股引擎与插槽运行器（纯 Python 标准库）")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT), help="数据目录（默认 {WS}/data）")
    ap.add_argument("--panel-dir", default=None, help="面板输出目录（默认 <data-dir>/panel）")
    ap.add_argument("--out-dir", default=None, help="插件输出目录（默认 PANEL_V2_OUT_DIR 或 <data-dir>/panel_v2）")
    ap.add_argument("--out", default=None, help="输出 JSON 路径（覆盖默认目标路径）")
    ap.add_argument("--slot", default="", help="插槽 ID：public_classic 或自定义 Python 插槽 ID（独立落盘，不碰 selection_latest.json）")
    ap.add_argument("--date", default=None, help="目标交易日 YYYY-MM-DD / YYYYMMDD")
    ap.add_argument("--live", action="store_true", help="盘中现算模式（叠加实时快照，默认输出 selection_live.json）")
    ap.add_argument("--dry-run", action="store_true", help="只算不落盘")
    args = ap.parse_args(argv)

    data_dir = Path(args.data_dir).expanduser().resolve()
    panel_dir = Path(args.panel_dir).expanduser().resolve() if args.panel_dir else (data_dir / "panel")
    out_dir = Path(args.out_dir).expanduser().resolve() if args.out_dir else OUT_DIR_DEFAULT
    out_path = Path(args.out).expanduser().resolve() if args.out else None
    try:
        build_selection_snapshot(
            data_dir,
            panel_dir,
            out_path=out_path,
            out_dir=out_dir,
            slot=args.slot,
            asof=args.date,
            live=args.live,
            dry_run=args.dry_run,
        )
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"[selection] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
