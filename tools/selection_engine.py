# -*- coding: utf-8 -*-
"""tools/selection_engine.py · 开源社区公开替代版选股引擎（纯 Python 标准库）。

声明
----
本仓库不公开自有实盘精调选股公式（B1 / B2 / B3 / 砖型图 / 单针精调版）。
本脚本采用社区公开的经典趋势与波段规则（如知行双线 + 经典 KDJ(9,3,3) + 缩量回调/放量确认/
长下影探底/4 周期砖型翻红等公开替代实现）生成与 `selection_latest.json` 完全同构的产物，
供独立部署与界面联调使用，并在 `meta.formula_tier = "community_public"` 与 `meta.disclaimer`
中如实标注。

数据输入（全部只读 `mode=ro`）
------------------------------
  - `{data_dir}/track_pool.db` (`kline` + `float_anchor`)
  - `{data_dir}/ths_board.db` (`board` / `board_member` / `concept` / `concept_member`)
  - `{data_dir}/amv_board.db` (`sector_daily` / `stock_amv`)
  - 可选：`{data_dir}/stock_names.json`、`{panel_dir}/amv_regime_latest.json`、
    `{panel_dir}/amv_mainline_v3_latest.json`、`{data_dir}/panel_v2/score/latest.json`、`{panel_dir}/watchlist.json`

用法
----
  python tools/selection_engine.py --data-dir D:\\mydata --panel-dir D:\\mydata\\panel
  python tools/selection_engine.py --demo --out D:\\tmp\\selection_latest.json
  python tools/selection_engine.py --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.lib.indicators import yellow_white_lines  # noqa: E402

WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DATA_DIR_DEFAULT = Path(os.environ.get("PANEL_V2_DATA_DIR") or (WS / "data"))

DISCLAIMER = "自有核心选股公式不开源，当前选股信号由社区公开替代公式计算，仅供参考。"

GROUP_ORDER: Tuple[str, ...] = (
    "精选Top30", "B1", "B2", "B3", "单针", "动能", "砖形图",
    "周B1", "龙头回调", "二次探底", "池内买点", "五日线", "共振",
)

BADGE_CLS: Dict[str, str] = {
    "B1": "b1", "B2": "b2", "B3": "b3", "单针": "pin", "动能": "mom",
    "砖形图": "brick", "周B1": "wb1", "龙头回调": "lp", "二次探底": "d2",
    "池内买点": "pool", "五日线": "ma5", "共振": "res",
}

BADGE_DESC: Dict[str, str] = {
    "B1": "B1（白>黄 + KDJ.J≤12 + 缩量温和回调）",
    "B2": "B2（低位J后放量中阳站上白线确认）",
    "B3": "B3（B2后缩量回踩白线不破再收阳）",
    "砖形图": "砖形图（4日极值通道平滑由绿翻红 + 白>黄）",
    "单针": "单针（白>黄 + 长下影探底收回）",
    "周B1": "周B1（周线多头 + 周KDJ.J≤12 缩量）",
    "五日线": "五日线（白>黄 + 缩量回踩MA5企稳）",
    "二次探底": "二次探底（20日内二次回踩前低不破收阳）",
    "龙头回调": "龙头回调（主线高分板块成员回踩白线）",
    "动能": "动能（放量突破20日高点 + 白>黄）",
    "共振": "共振（同日命中≥2项买点信号）",
    "池内买点": "池内买点（自选池标的命中买点）",
}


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


# ---------------------------------------------------------------- 社区公开指标纯函数
def compute_kdj(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], n: int = 9) -> Tuple[List[float], List[float], List[float]]:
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


def compute_brick_series(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], n: int = 4) -> List[float]:
    """社区公开 4 周期砖型动量序列（基于 4 日极值通道位置 + 3 日平滑）。"""
    m = len(closes)
    raw: List[float] = []
    for i in range(m):
        lo_i = max(0, i - n + 1)
        hhv = max(highs[lo_i:i + 1])
        llv = min(lows[lo_i:i + 1])
        val = 50.0 if (hhv - llv) <= 1e-12 else (hhv - closes[i]) / (hhv - llv) * 100.0
        raw.append(100.0 - val)
    # 3 日平滑形成砖型柱高度
    out: List[float] = []
    s = 0.0
    for i, v in enumerate(raw):
        s += v
        if i >= 3:
            s -= raw[i - 3]
        out.append(s / float(min(i + 1, 3)))
    return out


def aggregate_weekly_bars(bars: Sequence[Tuple[str, float, float, float, float, float]]) -> List[Tuple[str, float, float, float, float, float]]:
    """日线 `[(d8, o, h, l, c, v)]` 按 ISO 周聚合为周线。"""
    weeks: List[Tuple[str, float, float, float, float, float]] = []
    cur_key: Optional[Tuple[int, int]] = None
    cur_d = ""
    o = h = l = c = v = 0.0
    for d8, bo, bh, bl, bc, bv in bars:
        try:
            iso = dt.date(int(d8[:4]), int(d8[4:6]), int(d8[6:8])).isocalendar()
            wk = (iso[0], iso[1])
        except ValueError:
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


def evaluate_stock_signals(
    bars: Sequence[Tuple[str, float, float, float, float, float]],
    *,
    is_st: bool = False,
    is_mainline_leader: bool = False,
) -> Optional[Dict[str, Any]]:
    """对单只股票（升序 `[(d8, open, high, low, close, vol)]`，至少 120 根）运行社区公开替代公式。"""
    n = len(bars)
    if n < 25:
        return None

    dates = [b[0] for b in bars]
    opens = [b[1] for b in bars]
    highs = [b[2] for b in bars]
    lows = [b[3] for b in bars]
    closes = [b[4] for b in bars]
    vols = [b[5] for b in bars]

    if closes[-1] <= 0 or closes[-2] <= 0:
        return None

    yellow, white = yellow_white_lines(closes)
    _ks, _ds, js = compute_kdj(highs, lows, closes, n=9)
    bricks = compute_brick_series(highs, lows, closes, n=4)

    i = n - 1
    c_now, o_now, h_now, l_now, v_now = closes[i], opens[i], highs[i], lows[i], vols[i]
    c_prev, v_prev = closes[i - 1], vols[i - 1]
    pct = (c_now / c_prev - 1.0) * 100.0

    y_now = yellow[i]
    w_now = white[i]
    j_now = js[i]
    j_prev = js[i - 1]

    # 均量与量比
    vol5_prev = sum(vols[max(0, i - 5):i]) / float(max(1, min(5, i)))
    vol20_prev = sum(vols[max(0, i - 20):i]) / float(max(1, min(20, i)))
    vol_ratio = (v_now / vol5_prev) if vol5_prev > 0 else 1.0
    mav_pct = ((c_now / w_now - 1.0) * 100.0) if (w_now and w_now > 0) else 0.0

    # 多头趋势基底：白线 > 黄线（若历史不足 114 根则以白线向上替代）
    trend_bull = (y_now is not None and w_now > y_now) or (y_now is None and i >= 20 and w_now > white[i - 5])

    def _is_b1_at(idx: int) -> bool:
        if idx < 6:
            return False
        yi = yellow[idx]
        wi = white[idx]
        tb = (yi is not None and wi > yi) or (yi is None and idx >= 20 and wi > white[idx - 5])
        if not tb:
            return False
        p_i = (closes[idx] / closes[idx - 1] - 1.0) * 100.0 if closes[idx - 1] > 0 else 0.0
        v5 = sum(vols[max(0, idx - 5):idx]) / float(max(1, min(5, idx)))
        return bool(js[idx] <= 12.0 and v5 > 0 and vols[idx] < v5 * 0.88 and -4.5 <= p_i <= 2.5)

    def _is_b2_at(idx: int) -> bool:
        if idx < 6 or closes[idx - 1] <= 0 or vols[idx - 1] <= 0:
            return False
        p_i = (closes[idx] / closes[idx - 1] - 1.0) * 100.0
        prev_b1_or_lowj = any(_is_b1_at(k) for k in range(max(6, idx - 3), idx)) or (js[idx - 1] < 20.0 and js[idx] > js[idx - 1])
        return bool(prev_b1_or_lowj and p_i >= 3.5 and closes[idx] >= white[idx] and vols[idx] > vols[idx - 1] * 1.2)

    sigs: List[str] = []

    # 1. B1
    if _is_b1_at(i):
        sigs.append("B1")

    # 2. B2
    if _is_b2_at(i):
        sigs.append("B2")

    # 3. B3（前 1-5 日出过 B2，缩量回踩白线不破再收阳）
    if any(_is_b2_at(k) for k in range(max(6, i - 5), i)):
        if c_now >= w_now * 0.985 and pct > 0.0 and (v_prev <= 0 or v_now <= v_prev * 1.15):
            sigs.append("B3")

    # 4. 砖形图（前一日绿砖、当日红砖翻多 + 白>黄）
    if trend_bull and i >= 2:
        if bricks[i - 1] < bricks[i - 2] and bricks[i] > bricks[i - 1] and bricks[i - 1] <= 45.0:
            sigs.append("砖形图")

    # 5. 单针（长下影线探底收回 + 白>黄）
    if trend_bull:
        amp = h_now - l_now
        body = abs(c_now - o_now)
        lower_shadow = min(o_now, c_now) - l_now
        anchor = max(w_now, y_now) if y_now is not None else w_now
        if amp > 0 and lower_shadow >= max(body * 2.0, amp * 0.5) and l_now <= anchor * 1.03 and c_now >= anchor * 0.98:
            sigs.append("单针")

    # 6. 周B1
    wk_bars = aggregate_weekly_bars(bars)
    if len(wk_bars) >= 21:
        w_h = [x[2] for x in wk_bars]
        w_l = [x[3] for x in wk_bars]
        w_c = [x[4] for x in wk_bars]
        w_v = [x[5] for x in wk_bars]
        _wk, _wd, w_j = compute_kdj(w_h, w_l, w_c, n=9)
        ma20_w = sum(w_c[-20:]) / 20.0
        vol5_w = sum(w_v[-6:-1]) / 5.0
        if w_c[-1] >= ma20_w * 0.98 and w_j[-1] <= 12.0 and vol5_w > 0 and w_v[-1] < vol5_w * 0.9:
            sigs.append("周B1")

    # 7. 五日线（白>黄 + 缩量回踩 MA5 企稳）
    ma5 = sum(closes[-5:]) / 5.0
    if trend_bull and l_now <= ma5 * 1.01 and c_now >= ma5 * 0.995 and vol_ratio < 0.95 and -1.5 <= pct <= 3.0:
        sigs.append("五日线")

    # 8. 二次探底（近 20 日前低不破 + 当日收阳）
    if n >= 22:
        prev_low20 = min(lows[i - 20:i - 3])
        if prev_low20 > 0 and prev_low20 * 0.98 <= l_now <= prev_low20 * 1.03 and c_now > o_now and pct > 0.5:
            sigs.append("二次探底")

    # 9. 动能（放量突破近 20 日高点 + 白>黄）
    if n >= 22 and trend_bull:
        prev_hi20 = max(highs[i - 20:i])
        if c_now > prev_hi20 and vol20_prev > 0 and v_now > vol20_prev * 1.5 and pct >= 3.0:
            sigs.append("动能")

    # 10. 龙头回调（主线角色 + 回踩白线）
    if is_mainline_leader and trend_bull and abs(mav_pct) <= 3.5 and j_now <= 45.0:
        sigs.append("龙头回调")

    if not sigs:
        return None

    # 共振（同日命中 >= 2 项核心买点）
    core_hits = [s for s in sigs if s in ("B1", "B2", "B3", "砖形图", "单针", "周B1", "动能")]
    if len(core_hits) >= 2:
        sigs.append("共振")

    # 社区公开纪律 Z哥精纯标记（非私有精调版）
    ret3 = ((c_now / closes[i - 3] - 1.0) * 100.0) if (i >= 3 and closes[i - 3] > 0) else 0.0
    reasons: List[str] = []
    if is_st:
        reasons.append("ST标的")
    if ret3 > 18.0:
        reasons.append("近3日涨幅偏大")
    if not trend_bull:
        reasons.append("未满足白线>黄线")
    zg_ok = (len(reasons) == 0)
    zg_strats = [s for s in sigs if s in ("B1", "B2", "B3", "单针", "砖形图")]

    # 近 30 日 spark（与前端 cells.js / prefs.js 严格同构）
    tail_start = max(0, n - 30)
    spark = {
        "close": [round(closes[k], 2) for k in range(tail_start, n)],
        "yellow": [None if yellow[k] is None else round(yellow[k], 2) for k in range(tail_start, n)],
        "white": [round(white[k], 2) for k in range(tail_start, n)],
    }

    # 简单结构防守位（近 20 日低点）
    def_low = min(lows[max(0, i - 20):i + 1])
    dist_pct = round((c_now / def_low - 1.0) * 100.0, 2) if def_low > 0 else 0.0
    prim_sig = sigs[0]
    if prim_sig == "B1":
        buy_hint = f"B1缩量低吸：J={j_now:.1f} · 量比{vol_ratio:.2f} · 20日防线 {def_low:.2f} (+{dist_pct:.1f}%)"
    elif prim_sig == "B2":
        buy_hint = f"B2放量转强：当日{pct:+.2f}% · 量比{vol_ratio:.2f} · 站上白线{mav_pct:+.1f}%"
    elif prim_sig == "B3":
        buy_hint = f"B3回踩确认：距白线{mav_pct:+.1f}% · 量比{vol_ratio:.2f} · 防线 {def_low:.2f}"
    elif prim_sig == "砖形图":
        buy_hint = f"砖型由绿翻红：多头趋势 · J={j_now:.1f} · 距防线+{dist_pct:.1f}%"
    elif prim_sig == "单针":
        buy_hint = f"单针下影探底：均线支撑企稳 · 量比{vol_ratio:.2f} · 防线 {def_low:.2f}"
    else:
        buy_hint = f"{prim_sig}：距白线{mav_pct:+.1f}% · 量比{vol_ratio:.2f} · 20日防线 {def_low:.2f} (+{dist_pct:.1f}%)"

    return {
        "sigs": sigs,
        "pct": round(pct, 2),
        "close": round(c_now, 2),
        "vol": v_now,
        "vol_ratio": round(vol_ratio, 2),
        "mav_pct": round(mav_pct, 2),
        "j": round(j_now, 1),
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
        "zg": {
            "ok": zg_ok,
            "wb": bool(trend_bull),
            "ty3": round(ret3, 1),
            "reasons": reasons,
            "pass": {s: zg_ok for s in zg_strats},
        },
        "zg_clean": bool(zg_ok and len(zg_strats) > 0),
        "zg_tier": 1 if (zg_ok and len(zg_strats) > 0) else 2,
        "zg_strats": zg_strats,
        "zg_buy_hint": buy_hint,
        "kline_asof": _d8_to_iso(dates[-1]),
    }


def _fetch_live_bars_map(ts_codes: Sequence[str], log=print) -> Dict[str, Tuple[str, float, float, float, float, float]]:
    """盘中现算：延迟导入 eltdx 批量拉取当日实时快照，返回 {ts_code: (d8, o, h, l, c, vol)}。"""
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
    out: Dict[str, Tuple[str, float, float, float, float, float]] = {}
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
                    out[ts] = (today8, op, hi, lo, last, vol_h * 100.0)
    except Exception as exc:  # noqa: BLE001
        log(f"[selection][live] eltdx 快照拉取异常（回退收盘口径）：{type(exc).__name__}: {exc}")
    return out


def build_selection_snapshot(
    data_dir: Path,
    panel_dir: Optional[Path] = None,
    *,
    out_path: Optional[Path] = None,
    asof: Optional[str] = None,
    live: bool = False,
    dry_run: bool = False,
    log=print,
) -> Dict[str, Any]:
    """扫描 `track_pool.db` 生成与 `selection_latest.json` 完全同构的社区公开替代快照。"""
    t0 = time.time()
    ddir = Path(data_dir).expanduser().resolve()
    pdir = Path(panel_dir).expanduser().resolve() if panel_dir else (ddir / "panel")
    default_name = "selection_live.json" if live else "selection_latest.json"
    target = Path(out_path).expanduser().resolve() if out_path else (pdir / default_name)

    track_db = ddir / "track_pool.db"
    if not track_db.is_file():
        raise FileNotFoundError(f"track_pool.db 不存在：{track_db}")

    # 1. 读可选上游元数据
    names_raw = _read_json_opt(ddir / "stock_names.json")
    names_map: Dict[str, str] = {}
    src_names = names_raw.get("names") if isinstance(names_raw.get("names"), dict) else names_raw
    if isinstance(src_names, dict):
        for k, v in src_names.items():
            names_map[str(k).split(".")[0].zfill(6)] = str(v)

    regime_doc = _read_json_opt(pdir / "amv_regime_latest.json")
    ml_doc = _read_json_opt(pdir / "amv_mainline_v3_latest.json")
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

    # 3. 读 kline & float_anchor（最近 145 个交易日足够计算 114 日黄线与周线 B1）
    con_k = _ro_connect(track_db)
    try:
        tbls_k = {r[0] for r in con_k.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        float_map: Dict[str, float] = {}
        if "float_anchor" in tbls_k:
            for c, sh in con_k.execute("SELECT code, float_shares FROM float_anchor"):
                if sh is not None and float(sh) > 0:
                    float_map[str(c).split(".")[0].zfill(6)] = float(sh)

        asof8 = str(asof).replace("-", "")[:8] if asof else None
        if asof8:
            d_rows = [r[0] for r in con_k.execute(
                "SELECT DISTINCT trade_date FROM kline WHERE trade_date<=? ORDER BY trade_date DESC LIMIT 145",
                (asof8,),
            )]
        else:
            d_rows = [r[0] for r in con_k.execute(
                "SELECT DISTINCT trade_date FROM kline ORDER BY trade_date DESC LIMIT 145"
            )]
        if not d_rows:
            raise RuntimeError("track_pool.db::kline 无可用交易日")
        min_d8 = min(d_rows)
        max_d8 = max(d_rows)
        signal_date = _d8_to_iso(max_d8)

        bars_by_ts: Dict[str, List[Tuple[str, float, float, float, float, float]]] = defaultdict(list)
        for ts, td, o, h, l, c, v in con_k.execute(
            "SELECT ts_code, trade_date, open, high, low, close, vol FROM kline "
            "WHERE trade_date>=? AND trade_date<=? ORDER BY ts_code, trade_date",
            (min_d8, max_d8),
        ):
            if c is None or v is None:
                continue
            c_f = float(c)
            bars_by_ts[str(ts)].append((
                str(td),
                float(o) if o is not None else c_f,
                float(h) if h is not None else c_f,
                float(l) if l is not None else c_f,
                c_f,
                float(v),
            ))
    finally:
        con_k.close()

    live_bars: Dict[str, Tuple[str, float, float, float, float, float]] = {}
    today_iso = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d")
    if live:
        live_bars = _fetch_live_bars_map(list(bars_by_ts.keys()), log=log)
        signal_date = today_iso

    # 4. 逐股评估社区公开替代信号（先算全市场 20 日涨幅中位数，用于卡片相对强弱胶囊）
    ret20_map: Dict[str, float] = {}
    for ts_code, bars in bars_by_ts.items():
        if len(bars) >= 21 and bars[-21][4] > 0 and bars[-1][4] > 0:
            ret20_map[ts_code] = (bars[-1][4] / bars[-21][4] - 1.0) * 100.0
    ret20_sorted = sorted(ret20_map.values())
    med_ret20 = ret20_sorted[len(ret20_sorted) // 2] if ret20_sorted else 0.0

    grouped: Dict[str, List[Dict[str, Any]]] = {g: [] for g in GROUP_ORDER}
    all_hits: List[Dict[str, Any]] = []
    board_map: Dict[str, Dict[str, Any]] = {}

    for ts_code, bars in sorted(bars_by_ts.items()):
        c6 = ts_code.split(".")[0].zfill(6)
        sc_rec = score_by_c6.get(c6)
        nm = names_map.get(c6) or str((sc_rec or {}).get("name") or "").strip() or c6
        is_st = ("ST" in nm.upper())
        ml_info = ml_summary.get(c6) or {}
        is_ml_lead = bool(ml_info.get("is_sa_leader") or ml_info.get("is_core_mid"))

        eval_bars = bars
        lb = live_bars.get(ts_code)
        if lb is not None and bars:
            if bars[-1][0] == lb[0]:
                eval_bars = list(bars[:-1]) + [lb]
            else:
                eval_bars = list(bars) + [lb]

        ev = evaluate_stock_signals(eval_bars, is_st=is_st, is_mainline_leader=is_ml_lead)
        if ev is None:
            continue

        sh = float_map.get(c6, 0.0)
        mcap_yi = round((ev["close"] * sh) / 1e8, 1) if sh > 0 else None
        turnover_pct = round((ev["vol"] / sh) * 100.0, 2) if (sh > 0 and ev["vol"] > 0) else None
        rs_20d = round(ret20_map[ts_code] - med_ret20, 2) if ts_code in ret20_map else None
        sec = sector_by_c6.get(c6) or {"code": "", "name": "", "regime": ""}
        sc_val = float(sc_rec.get("score")) if (sc_rec and sc_rec.get("score") is not None) else 50.0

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

        badges = [{"label": s, "cls": BADGE_CLS.get(s, "b1"), "desc": BADGE_DESC.get(s, s)} for s in ev["sigs"]]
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
            "rs_u40_ok": (rs_20d >= 0.0) if rs_20d is not None else None,
            "mcap_yi": mcap_yi,
            "mcap_src": "anchor" if mcap_yi is not None else "none",
            "flow_yi": None,
            "defense": ev["defense"],
            "defense_src": "community_public",
            "pin": {"short": None, "long": None},
            "spark": ev["spark"],
            "quote_asof": signal_date,
            "kline_asof": ev["kline_asof"],
            "zg": ev["zg"],
            "zg_clean": ev["zg_clean"],
            "zg_tier": ev["zg_tier"],
            "zg_strats": ev["zg_strats"],
            "zg_buy_hint": ev["zg_buy_hint"],
            "score": {"base": round(sc_val, 2), "grade": (sc_rec or {}).get("grade") or "B"},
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

        for s in ev["sigs"]:
            if s in grouped:
                r_copy = dict(row_base)
                r_copy["group"] = s
                r_copy["sig"] = s
                grouped[s].append(r_copy)
        if c6 in wl_codes:
            r_pool = dict(row_base)
            r_pool["group"] = "池内买点"
            grouped["池内买点"].append(r_pool)

    # 精选Top30：优先 Z哥精纯 + 主线 S/A + 公开打分降序
    def _top_key(r: Dict[str, Any]) -> Tuple[int, int, float]:
        ml_g = ((r.get("mainline") or {}).get("g") or "D")
        ml_bonus = 2 if ml_g == "S" else (1 if ml_g == "A" else 0)
        return (1 if r.get("zg_clean") else 0, ml_bonus, float((r.get("score") or {}).get("base") or 0.0))

    top30 = sorted(all_hits, key=_top_key, reverse=True)[:30]
    for rank_i, r in enumerate(top30, 1):
        rc = dict(r)
        rc["group"] = "精选Top30"
        rc["zg_rank"] = rank_i
        grouped["精选Top30"].append(rc)

    for g_name, g_rows in grouped.items():
        if g_name != "精选Top30":
            g_rows.sort(key=_top_key, reverse=True)
            for idx, r in enumerate(g_rows, 1):
                r["zg_rank"] = idx

    groups_out = [
        {"key": g, "name": g, "count": len(grouped[g]), "rows": grouped[g]}
        for g in GROUP_ORDER
    ]

    meta_doc: Dict[str, Any] = {
        "schema_version": "1.0.0",
        "document_type": "selection",
        "generated_at": _now_str(),
        "source": "tools/selection_engine.py" + (" --live" if live else ""),
        "producer": "tools/selection_engine.py",
        "trade_date": signal_date,
        "signal_date": signal_date,
        "formula_tier": "community_public",
        "disclaimer": DISCLAIMER,
        "note": DISCLAIMER,
    }
    if live:
        meta_doc["mode"] = "intraday"

    group_sigs_out = {
        g: [{"code": g, "label": g, "cls": BADGE_CLS.get(g, "b1"), "desc": BADGE_DESC.get(g, g)}]
        for g in GROUP_ORDER if g not in ("精选Top30", "池内买点", "共振")
    }
    group_filters_out = {
        "B1": [], "B2": [], "B3": [], "动能": [],
        "单针": [{"type": "pin_rsv"}],
    }

    doc: Dict[str, Any] = {
        "meta": meta_doc,
        "date": signal_date,
        "amv_regime": {
            "state": regime_doc.get("state") or "",
            "asof": regime_doc.get("date") or signal_date,
            "amv": regime_doc.get("amv"),
            "ma10": regime_doc.get("ma10"),
            "pct": regime_doc.get("pct"),
        },
        "mainline_meta": {
            "asof": (ml_doc.get("meta") or {}).get("asof") or "",
            "counts": (ml_doc.get("meta") or {}).get("counts") or {},
        },
        "leader_pullback_watch": {
            "amv_state": regime_doc.get("state") or "",
            "count": len(grouped["龙头回调"]),
            "rows": grouped["龙头回调"][:20],
        },
        "asof": {"signal_date": signal_date, "quote": signal_date, "kline": signal_date,
                 "amv": regime_doc.get("date") or "", "board": signal_date},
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
        "hot_concepts": {"asof": signal_date, "window_days": 5, "level": "CONCEPT", "rule": "community_public", "boards": [], "stocks": {}},
        "stats": {"hits": len(all_hits), "groups": len(groups_out), "scored": len(score_by_c6)},
        "warnings": [],
        "score_warn": [],
        "groups": groups_out,
    }

    if not dry_run:
        _atomic_write_json(target, doc)

    log(f"[selection] 完成（{time.time() - t0:.2f}s）：date={signal_date} hits={len(all_hits)} "
        f"B1={len(grouped['B1'])} B2={len(grouped['B2'])} B3={len(grouped['B3'])} "
        f"砖形图={len(grouped['砖形图'])} 单针={len(grouped['单针'])} dry_run={dry_run}")
    return doc


def build_demo_selection_payload(date: str, recs: Sequence[Dict[str, Any]], book: Dict[str, List[Dict[str, str]]]) -> Dict[str, Any]:
    """供 `seed_demo.py` 调用：生成与 `selection_latest.json` 完全同构的 DEMO 选股快照。"""
    asof = f"{date} 15:00:00"
    sample_specs = [
        ("B1", 0, 0, -1.25, 0.72, 6.4, True),
        ("B1", 1, 0, 0.85, 0.81, 9.2, True),
        ("B2", 2, 0, 4.60, 1.65, 28.5, True),
        ("B3", 3, 0, 1.90, 0.92, 41.0, True),
        ("砖形图", 4, 0, 2.35, 1.18, 22.1, True),
        ("单针", 5, 0, 0.45, 0.88, 15.8, True),
    ]
    grouped: Dict[str, List[Dict[str, Any]]] = {g: [] for g in GROUP_ORDER}
    all_rows: List[Dict[str, Any]] = []
    board_map: Dict[str, Dict[str, Any]] = {}

    for idx, (sig, r_idx, m_idx, pct, vr, j_val, zg_ok) in enumerate(sample_specs, 1):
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
        badge = {"label": sig, "cls": BADGE_CLS.get(sig, "b1"), "desc": BADGE_DESC.get(sig, sig)}
        row = {
            "code": ts, "code6": c6, "name": m["name"],
            "badges": [badge], "badge": badge, "sig": sig, "group": sig,
            "sector": {"code": rec["code"], "name": rec["name"], "regime": rec["state"]},
            "concept": {"n": "示例概念", "src": "ml", "g": "S" if idx <= 2 else "A", "more": []},
            "pct": pct, "turnover": round(2.4 + idx * 0.6, 2), "vol_ratio": vr, "mav_pct": 0.8, "j": j_val,
            "rs_u40_20d": round(6.5 - idx * 0.9, 1), "rs_u40_ok": True,
            "mcap_yi": round(65.0 + idx * 12.0, 1), "mcap_src": "demo", "flow_yi": None,
            "defense": {"kind": "N型", "label": "20日结构低位", "line": "LOW20", "price": round(base_p * 0.93, 2),
                        "status": "above", "rule": "DEMO", "distance_pct": 7.5},
            "defense_src": "demo", "pin": {"short": None, "long": None}, "spark": spark,
            "quote_asof": date, "kline_asof": date,
            "zg": {"ok": zg_ok, "wb": True, "ty3": 3.2, "reasons": [], "pass": {sig: zg_ok}},
            "zg_clean": zg_ok, "zg_tier": 1, "zg_strats": [sig], "zg_rank": idx,
            "zg_buy_hint": f"{sig}示例：J={j_val:.1f} · 量比{vr:.2f} · 20日低点防线 {base_p * 0.93:.2f} (+7.5%)",
            "score": {"base": round(88.0 - idx * 2.5, 1), "grade": "A"},
            "mainline": {"g": "S" if idx <= 2 else "A", "st": "MAIN_UP", "lb": "主升", "k": "accel", "sn": rec["name"]},
            "role": None,
        }
        board_map[c6] = {
            "industry": rec["name"], "concepts": ["示例概念"],
            "ind": [rec["name"]], "ind_codes": [rec["code"]], "con": ["示例概念"], "con_codes": [],
        }
        all_rows.append(row)
        grouped[sig].append(row)
        r_top = dict(row)
        r_top["group"] = "精选Top30"
        grouped["精选Top30"].append(r_top)

    groups_out = [{"key": g, "name": g, "count": len(grouped[g]), "rows": grouped[g]} for g in GROUP_ORDER]
    return {
        "meta": {
            "schema_version": "1.0.0", "document_type": "selection", "generated_at": asof,
            "source": "tools/selection_engine.py --demo", "producer": "tools/selection_engine.py",
            "trade_date": date, "signal_date": date, "demo": True,
            "formula_tier": "community_public", "disclaimer": DISCLAIMER, "note": DISCLAIMER,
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
        "group_sigs": {
            g: [{"code": g, "label": g, "cls": BADGE_CLS.get(g, "b1"), "desc": BADGE_DESC.get(g, g)}]
            for g in GROUP_ORDER if g not in ("精选Top30", "池内买点", "共振")
        },
        "group_filters": {"B1": [], "B2": [], "B3": [], "动能": [], "单针": [{"type": "pin_rsv"}]},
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
    ap = argparse.ArgumentParser(description="开源社区公开替代版选股引擎（Z哥战法公开版）")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT), help="数据目录（默认 {WS}/data）")
    ap.add_argument("--panel-dir", default=None, help="面板输出目录（默认 <data-dir>/panel）")
    ap.add_argument("--out", default=None, help="输出 JSON 路径（默认 <panel-dir>/selection_latest.json）")
    ap.add_argument("--date", default=None, help="目标交易日 YYYY-MM-DD / YYYYMMDD")
    ap.add_argument("--live", action="store_true", help="盘中现算模式（叠加实时快照，默认输出 selection_live.json）")
    ap.add_argument("--dry-run", action="store_true", help="只算不落盘")
    args = ap.parse_args(argv)

    data_dir = Path(args.data_dir).expanduser().resolve()
    panel_dir = Path(args.panel_dir).expanduser().resolve() if args.panel_dir else (data_dir / "panel")
    default_fn = "selection_live.json" if args.live else "selection_latest.json"
    out_path = Path(args.out).expanduser().resolve() if args.out else (panel_dir / default_fn)
    try:
        build_selection_snapshot(
            data_dir, panel_dir, out_path=out_path, asof=args.date, live=args.live, dry_run=args.dry_run
        )
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"[selection] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
