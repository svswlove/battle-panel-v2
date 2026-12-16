# -*- coding: utf-8 -*-
"""开源盘中实时行情与 AMV 实时采集器（纯标准库 + 延迟导入 eltdx）。"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DATA_DIR_DEFAULT = WS / "data"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.amv.core import is_bj, step_one_day_scalar  # noqa: E402
from tools.amv.store import load_boards  # noqa: E402

TZ_SH = dt.timezone(dt.timedelta(hours=8))
MAJOR_INDICES: Tuple[Tuple[str, str, str], ...] = (
    ("880008.SH", "sh880008", "全A"), ("000001.SH", "sh000001", "上证指数"),
    ("399001.SZ", "sz399001", "深证成指"), ("399006.SZ", "sz399006", "创业板指"),
    ("000688.SH", "sh000688", "科创50"), ("000016.SH", "sh000016", "上证50"),
    ("000300.SH", "sh000300", "沪深300"), ("000905.SH", "sh000905", "中证500"),
    ("000852.SH", "sh000852", "中证1000"), ("399303.SZ", "sz399303", "国证2000"),
)


def _now_sh() -> dt.datetime:
    return dt.datetime.now(TZ_SH)


def trading_phase_and_frac(now: Optional[dt.datetime] = None) -> Tuple[str, float]:
    t = now or _now_sh()
    if t.weekday() >= 5:
        return "CLOSED", 1.0
    hm = t.hour * 60 + t.minute
    if hm < 570:
        return "PREOPEN", 0.05
    if hm <= 690:
        return "MORNING", max(0.05, min(0.5, (hm - 570) / 240.0))
    if hm < 780:
        return "NOON_BREAK", 0.5
    if hm < 900:
        return "AFTERNOON", max(0.5, min(1.0, (120 + (hm - 780)) / 240.0))
    return "CLOSED", 1.0


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def _read_json_optional(path: Path) -> Dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        return doc if isinstance(doc, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _ro_connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def _infer_mkt(code6: str) -> str:
    if code6[:2] in ("43", "83", "87", "88", "92"):
        return "bj"
    return "sh" if code6[0] in ("6", "9", "5") else "sz"


def _code6_to_ts(code6: str) -> str:
    c = str(code6).strip()
    if "." in c:
        return c.upper()
    if len(c) == 8 and c[:2].lower() in ("sh", "sz", "bj"):
        return f"{c[2:]}.{c[:2].upper()}"
    c = c.zfill(6)
    return f"{c}.{_infer_mkt(c).upper()}"


def _ts_to_full(ts_code: str) -> str:
    s = str(ts_code).strip()
    if len(s) == 8 and s[:2].lower() in ("sh", "sz", "bj"):
        return s.lower()
    if "." in s:
        c, m = s.split(".", 1)
        return f"{m.lower()}{c.zfill(6)}"
    c = s.zfill(6)
    return _infer_mkt(c) + c


def _load_amv_baseline(amv_db: Path) -> Tuple[str, Dict[str, Tuple[Optional[float], Optional[float]]], float, Dict[str, float], Dict[str, float]]:
    if not amv_db.is_file():
        return "", {}, 0.0, {}, {}
    con = _ro_connect(amv_db)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        row = con.execute("SELECT date, total FROM daily_total ORDER BY date DESC LIMIT 1").fetchone() if "daily_total" in tables else None
        state_date = str(row[0]) if row and row[0] else ""
        prev_total = float(row[1]) if row and row[1] else 0.0
        stock_state: Dict[str, Tuple[Optional[float], Optional[float]]] = {}
        if "stock_state" in tables:
            cols = {r[1] for r in con.execute("PRAGMA table_info(stock_state)")}
            sh_col = "sh" if "sh" in cols else "prev_sh"
            rows = con.execute(f"SELECT stock, alive, {sh_col} FROM stock_state WHERE date=?", (state_date,)).fetchall() if state_date else []
            if not rows:
                rows = con.execute(f"SELECT stock, alive, {sh_col} FROM stock_state").fetchall()
            for stk, al, sh in rows:
                stock_state[str(stk)] = (None if al is None else float(al), None if sh is None else float(sh))
        prev_l2, prev_idx = {}, {}
        if "sector_daily" in tables and state_date:
            for lvl, code, amv in con.execute("SELECT level, code, amv FROM sector_daily WHERE date=? AND level IN ('L2', 'INDEX')", (state_date,)):
                (prev_l2 if lvl == "L2" else prev_idx)[str(code)] = float(amv)
        return state_date, stock_state, prev_total, prev_l2, prev_idx
    finally:
        con.close()


def _extract_records(raw: Any) -> List[Any]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return list(raw)
    for attr in ("records", "snapshots", "bars", "rows", "items"):
        if (val := getattr(raw, attr, None)) is not None:
            return list(val)
    return []


def _pick_float(obj: Any, names: Sequence[str], default: float = 0.0) -> float:
    is_dict = isinstance(obj, dict)
    for name in names:
        val = obj.get(name) if is_dict else getattr(obj, name, None)
        if val is None or isinstance(val, bool):
            continue
        try:
            fv = float(val)
            if math.isfinite(fv):
                return fv
        except (TypeError, ValueError):
            continue
    return default


def _parse_quote_rec(rec: Any) -> Optional[Tuple[str, Dict[str, Any]]]:
    g = rec.get if isinstance(rec, dict) else (lambda k, d=None: getattr(rec, k, d))
    code_raw = str(g("full_code") or g("ts_code") or "").strip()
    if not code_raw:
        exch, c_only = str(g("exchange") or "").strip().lower(), str(g("code") or "").strip()
        code_raw = f"{exch}{c_only}" if (exch in ("sh", "sz", "bj") and len(c_only) == 6) else c_only
    if not code_raw:
        return None
    price = _pick_float(rec, ("price", "last_price", "last", "close"), 0.0)
    pre = _pick_float(rec, ("pre_close", "pre_close_price", "last_close_price", "last_close", "prev_close"), 0.0)
    open_px = _pick_float(rec, ("open_price", "open"), 0.0)
    raw_vs = g("vol_shares")
    vol_sh = (_pick_float(rec, ("vol_shares",), 0.0) if (raw_vs is not None and not isinstance(raw_vs, bool))
              else _pick_float(rec, ("total_hand", "volume_lots", "volume"), 0.0) * 100.0)
    ts_code = _code6_to_ts(code_raw)
    code6 = ts_code.split(".")[0]
    chg = round((price / pre - 1.0) * 100.0, 4) if (price > 0.0 and pre > 0.0) else 0.0
    qt = g("quote_time")
    return code6, {
        "code": code6, "ts_code": ts_code, "name": str(g("name") or "") or code6,
        "price": price, "pre_close": pre, "open": open_px, "change_pct": chg,
        "vol_shares": max(0.0, vol_sh), "amount": max(0.0, _pick_float(rec, ("amount",), 0.0)),
        "quote_time": str(qt) if qt is not None else None,
    }


def _median_pct_of_quotes(stock_quotes: Dict[str, Dict[str, Any]]) -> Optional[float]:
    vals = sorted(q["change_pct"] for q in (stock_quotes or {}).values() if q.get("price", 0.0) > 0.0 and q.get("pre_close", 0.0) > 0.0)
    if len(vals) < 200:
        return None
    mid = len(vals) // 2
    return round(float(vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) * 0.5), 4)


def _fetch_panic_intraday_points(client: Any, pc9: float = 1000.0) -> List[Dict[str, Any]]:
    today_fn = getattr(getattr(client, "minutes", None), "today", None)
    if not callable(today_fn):
        return []
    try:
        m5, m6, m9 = [getattr(today_fn(c), "points", None) or [] for c in ("sh880005", "sh880006", "sh880009")]
    except Exception:  # noqa: BLE001
        return []
    if not (m5 and m6 and m9):
        return []

    def _to_map(pts: Sequence[Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for pt in pts:
            tl = str(getattr(pt, "time_label", None) or getattr(pt, "time", "") or "")[:5]
            if len(tl) == 5 and tl[2] == ":" and (("09:30" <= tl <= "11:30") or ("13:00" <= tl <= "15:00")):
                out[tl] = pt
        return out

    map5, map6, map9 = _to_map(m5), _to_map(m6), _to_map(m9)
    base9 = pc9 if (pc9 and pc9 > 0.0) else 1000.0
    res: List[Dict[str, Any]] = []
    for t in sorted(set(map5) & set(map6) & set(map9)):
        up_i = int(round(_pick_float(map5[t], ("price",), 0.0)))
        dn_i = int(round(_pick_float(map5[t], ("avg_price",), 0.0)))
        px9 = _pick_float(map9[t], ("price",), 0.0)
        if up_i + dn_i <= 0 or px9 <= 0.0:
            continue
        res.append({
            "t": t, "up": up_i, "down": dn_i,
            "limit_down": max(0, int(round(_pick_float(map6[t], ("avg_price",), 0.0)))),
            "limit_up": max(0, int(round(_pick_float(map6[t], ("price",), 0.0)))),
            "median_pct": round((px9 / base9 - 1.0) * 100.0, 4),
        })
    return res


def _fetch_turnover_5m(client: Any) -> Dict[str, Any]:
    get_fn = getattr(getattr(client, "bars", None), "get", None)
    if not callable(get_fn):
        return {}
    try:
        r_sh = _extract_records(get_fn("sh000001", period="5m", count=120))
        r_sz = _extract_records(get_fn("sz399106", period="5m", count=120))
    except Exception:  # noqa: BLE001
        return {}
    if not (r_sh and r_sz):
        return {}
    by_day_hm: Dict[str, Dict[str, float]] = {}
    for bar in (*r_sh, *r_sz):
        bt = getattr(bar, "time", None)
        if bt is None:
            continue
        d_str = bt.strftime("%Y-%m-%d") if hasattr(bt, "strftime") else str(bt)[:10]
        hm_str = bt.strftime("%H:%M") if hasattr(bt, "strftime") else str(bt)[11:16]
        amt = _pick_float(bar, ("amount",), 0.0)
        if len(d_str) == 10 and len(hm_str) == 5 and amt >= 0.0:
            day_map = by_day_hm.setdefault(d_str, {})
            day_map[hm_str] = day_map.get(hm_str, 0.0) + amt
    days = sorted(by_day_hm)
    if not days:
        return {}

    def _cum(day_key: str) -> List[Dict[str, Any]]:
        cum_val, pts = 0.0, []
        for hm in sorted(by_day_hm[day_key]):
            cum_val += by_day_hm[day_key][hm]
            pts.append({"t": hm, "a": round(cum_val, 2)})
        return pts

    out: Dict[str, Any] = {"today_date": days[-1], "series_today": _cum(days[-1])}
    if len(days) >= 2:
        out.update({"prev_date": days[-2], "series_prev": _cum(days[-2])})
    return out


def _hm_to_trad_min(hm: str) -> Optional[int]:
    try:
        total = int(hm[:2]) * 60 + int(hm[3:5])
    except (TypeError, ValueError):
        return None
    if total <= 690:
        return max(0, total - 570)
    return 120 if total < 780 else min(240, 120 + (total - 780))


def _interp_prev_turnover(series_prev: Sequence[Dict[str, Any]], hm_ref: str) -> Optional[float]:
    target = _hm_to_trad_min(hm_ref)
    if target is None or not series_prev:
        return None
    pts = sorted((tm, float(p["a"])) for p in series_prev
                 if (tm := _hm_to_trad_min(str(p.get("t") or ""))) is not None and p.get("a") is not None)
    if not pts:
        return None
    if target <= pts[0][0]:
        return pts[0][1] * (target / pts[0][0]) if pts[0][0] > 0 else pts[0][1]
    if target >= pts[-1][0]:
        return pts[-1][1]
    for (t0, a0), (t1, a1) in zip(pts, pts[1:]):
        if t0 <= target <= t1:
            return a1 if t1 == t0 else a0 + (a1 - a0) * ((target - t0) / (t1 - t0))
    return pts[-1][1]


def fetch_eltdx_snapshots(extra_ts_codes: Sequence[str] = ()) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    from eltdx import Client  # noqa: PLC0415

    client = Client(timeout=15)
    try:
        stock_quotes: Dict[str, Dict[str, Any]] = {}
        seen_ts: set[str] = set()
        page_size, start = 80, 0
        for _ in range(100):
            try:
                raw_page = client.quotes.list_by_category("沪深A股", sort_by="代码", start=start, count=page_size, ascending=True)
            except TypeError:
                for rec in _extract_records(client.quotes.list_by_category("沪深A股")):
                    if (parsed := _parse_quote_rec(rec)):
                        stock_quotes[parsed[0]] = parsed[1]
                break
            recs = _extract_records(raw_page)
            if not recs:
                break
            for rec in recs:
                if (parsed := _parse_quote_rec(rec)) and parsed[1]["ts_code"] not in seen_ts:
                    seen_ts.add(parsed[1]["ts_code"])
                    stock_quotes[parsed[0]] = parsed[1]
            start += len(recs)
            if len(recs) < page_size:
                break

        idx_map: Dict[str, Any] = {}
        idx_name_by_ts = {ts: nm for (ts, _fc, nm) in MAJOR_INDICES}
        idx_full = [fc for (_ts, fc, _nm) in MAJOR_INDICES] + ["sh880005", "sh880006", "sh880009", "sz399106"]
        pc9 = 1000.0
        for rec in _extract_records(client.quotes.get_snapshots(idx_full, on_missing="skip")):
            if not (parsed := _parse_quote_rec(rec)):
                continue
            info = parsed[1]
            ts = info["ts_code"]
            if ts == "880006.SH" and info["price"] >= 0.0 and info["open"] >= 0.0:
                idx_map["__breadth_880006__"] = {"limit_up": int(round(info["price"])), "limit_down": int(round(info["open"]))}
            elif ts == "880009.SH":
                if info["pre_close"] > 0.0:
                    pc9 = info["pre_close"]
                if info["price"] > 0.0 and pc9 > 0.0:
                    idx_map["__median_880009__"] = round((info["price"] / pc9 - 1.0) * 100.0, 4)
            elif ts == "399106.SZ" and info["amount"] > 0.0:
                idx_map["__sz_turnover__"] = info["amount"]
            elif ts in idx_name_by_ts:
                info["name"] = idx_name_by_ts[ts]
                idx_map[ts] = info

        if (panic_pts := _fetch_panic_intraday_points(client, pc9)):
            idx_map["__panic_points__"] = panic_pts
        if (to5 := _fetch_turnover_5m(client)):
            idx_map["__turnover_5m__"] = to5

        missing_extra = [_ts_to_full(ts) for ts in extra_ts_codes if ts.split(".")[0] not in stock_quotes]
        for i in range(0, len(missing_extra), 80):
            for rec in _extract_records(client.quotes.get_snapshots(missing_extra[i:i + 80], on_missing="skip")):
                if (parsed := _parse_quote_rec(rec)):
                    stock_quotes[parsed[0]] = parsed[1]
        return stock_quotes, idx_map
    finally:
        if callable(getattr(client, "close", None)):
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass


def collect_once(
    data_dir: Path, panel_dir: Optional[Path] = None, *, now: Optional[dt.datetime] = None,
    snapshot_provider: Optional[Callable[[Sequence[str]], Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]]] = None,
    dry_run: bool = False, log: Callable[[str], None] = print,
) -> Dict[str, Any]:
    t_now = now or _now_sh()
    asof, trade_date, date8 = t_now.strftime("%Y-%m-%d %H:%M:%S"), t_now.strftime("%Y-%m-%d"), t_now.strftime("%Y%m%d")
    phase, day_frac = trading_phase_and_frac(t_now)
    p_dir = panel_dir or (data_dir / "panel")
    state_date, stock_state, prev_total, prev_l2, prev_idx = _load_amv_baseline(data_dir / "amv_board.db")
    boards = load_boards(data_dir / "ths_board.db") if (data_dir / "ths_board.db").is_file() else {}
    l2_boards, idx_boards = boards.get("L2") or {}, boards.get("INDEX") or {}

    wl_ts_codes = [_code6_to_ts(str(it["code"])) for it in (_read_json_optional(p_dir / "watchlist.json").get("items") or [])
                   if isinstance(it, dict) and str(it.get("kind") or "stock") == "stock" and it.get("code")]
    raw_stocks, raw_indices = (snapshot_provider or fetch_eltdx_snapshots)(wl_ts_codes)
    raw_indices = raw_indices or {}

    stock_quotes: Dict[str, Dict[str, Any]] = {}
    for k, v in (raw_stocks or {}).items():
        if isinstance(v, dict) and (parsed := _parse_quote_rec({**v, "code": v.get("code") or k})):
            stock_quotes[parsed[0]] = parsed[1]

    adv = dec = flat = 0
    total_mkt_amt = 0.0
    for q in stock_quotes.values():
        if q["price"] <= 0.0:
            continue
        total_mkt_amt += q["amount"]
        if q["change_pct"] > 0.0:
            adv += 1
        elif q["change_pct"] < 0.0:
            dec += 1
        else:
            flat += 1

    live_contrib: Dict[str, float] = {}
    valid_cnt = denom_cnt = 0
    for stk, (al_prev, sh_prev) in stock_state.items():
        if is_bj(stk):
            continue
        denom_cnt += 1
        q = stock_quotes.get(stk)
        if not q or not sh_prev or sh_prev <= 0.0:
            continue
        eff_price = q["price"] if q["price"] > 0.0 else (q["pre_close"] if phase == "PREOPEN" and q["pre_close"] > 0.0 else 0.0)
        if eff_price > 0.0:
            _, _, contrib = step_one_day_scalar(al_prev, sh_prev, eff_price, q["vol_shares"], sh_prev, day_frac=day_frac)
            if contrib is not None:
                valid_cnt += 1
                live_contrib[stk] = contrib

    board_rows, l2_live_map = [], {}
    l2_total_live = l2_total_amt = 0.0
    for bcode in sorted(l2_boards):
        bname, members = l2_boards[bcode]
        non_bj = [m for m in members if not is_bj(m)]
        bamv = sum(live_contrib.get(m, 0.0) for m in non_bj)
        bamt = sum((stock_quotes[m]["amount"] for m in non_bj if m in stock_quotes), 0.0)
        l2_total_live += bamv
        l2_total_amt += bamt
        chgs = [stock_quotes[m]["change_pct"] for m in non_bj if m in stock_quotes and stock_quotes[m]["price"] > 0]
        chg_e = (sum(chgs) / len(chgs)) if chgs else 0.0
        w_num = sum(stock_quotes[m]["change_pct"] * stock_quotes[m]["amount"] for m in non_bj if m in stock_quotes and stock_quotes[m]["amount"] > 0)
        chg_w = (w_num / bamt) if bamt > 0.0 else chg_e
        p_amv = prev_l2.get(bcode, 0.0)
        amv_pct = ((bamv / p_amv - 1.0) * 100.0) if (p_amv > 0.0 and bamv > 0.0) else 0.0
        rec = {"code": bcode, "name": bname, "amv": round(bamv, 2), "amv_pct": round(amv_pct, 4),
               "amt": bamt, "change_pct": round(chg_e, 4), "chg_e": round(chg_e, 4), "chg_w": round(chg_w, 4)}
        board_rows.append(rec)
        l2_live_map[bcode] = rec

    all_live_amv = l2_total_live if l2_boards else sum(live_contrib.values())
    all_amv_pct = round(((all_live_amv / prev_total - 1.0) * 100.0), 4) if (prev_total > 0.0 and all_live_amv > 0.0) else 0.0
    track_boards = {
        bc: {"name": r["name"], "amv_pct": r["amv_pct"],
             "amt_share": round((r["amt"] / l2_total_amt) * 100.0, 4) if l2_total_amt > 0.0 else 0.0,
             "change_pct": r["change_pct"], "chg_e": r["chg_e"], "chg_w": r["chg_w"]}
        for bc, r in l2_live_map.items()
    }
    by_amv_pct = sorted(board_rows, key=lambda x: (-x["amv_pct"], x["code"]))
    leaders = [{k: r[k] for k in ("code", "name", "amv_pct", "change_pct")} for r in by_amv_pct[:5]]
    laggards = [{k: r[k] for k in ("code", "name", "amv_pct", "change_pct")} for r in reversed(by_amv_pct[-5:])]
    indices_amv = []
    for icode in sorted(idx_boards):
        iname, members = idx_boards[icode]
        iamv = sum(live_contrib.get(m, 0.0) for m in members if not is_bj(m))
        p_iamv = prev_idx.get(icode, 0.0)
        ipct = round(((iamv / p_iamv - 1.0) * 100.0), 4) if (p_iamv > 0.0 and iamv > 0.0) else 0.0
        indices_amv.append({"code": icode, "name": iname, "amv": round(iamv, 2), "amv_pct": ipct})

    cov_pct = round(valid_cnt / denom_cnt, 4) if denom_cnt > 0 else 0.0
    b880006 = raw_indices.get("__breadth_880006__")
    breadth_extra = ({"limit_up": int(b880006["limit_up"]), "limit_down": int(b880006["limit_down"])}
                     if isinstance(b880006, dict) and "limit_up" in b880006 and "limit_down" in b880006 else {})
    sh_amt = float((raw_indices.get("000001.SH") or {}).get("amount") or 0.0)
    sz_amt = float(raw_indices.get("__sz_turnover__") or ((raw_indices.get("399106.SZ") or {}).get("amount") or 0.0))
    if sh_amt > 0.0 and sz_amt > 0.0:
        total_mkt_amt = sh_amt + sz_amt

    amv_live_doc = {
        "meta": {"schema_version": "1.0.0", "document_type": "amv_live", "trade_date": trade_date,
                 "generated_at": asof, "producer": "tools/live_collector.py", "source": "eltdx:snapshot+v9(open-source)"},
        "asof": asof, "trade_date": trade_date, "tick_date": trade_date, "phase": phase,
        "source": "eltdx:snapshot+v9(open-source)", "state_date": state_date or trade_date,
        "coverage": {"valid": valid_cnt, "denom": denom_cnt, "denom_kind": "tradable", "pct": cov_pct, "threshold": 0.95, "ok": cov_pct >= 0.95 if denom_cnt > 0 else False},
        "all": {"amv": round(all_live_amv, 2), "amv_pct": all_amv_pct}, "indices": indices_amv,
        "sectors": {"leaders": leaders, "laggards": laggards},
        "forecast": {"ok": False, "note": "开源版不含盘中尾盘预测模型"},
        "breadth": {"advance": adv, "decline": dec, "flat": flat, **breadth_extra}, "holdings": [],
    }

    track_path = p_dir / "amv_live_sector_track.json"
    dates_map = _read_json_optional(track_path).get("dates")
    dates_map = dates_map if isinstance(dates_map, dict) else {}
    day_snaps = [s for s in (dates_map.get(date8) or []) if isinstance(s, dict) and abs(float(s.get("all") or 0.0)) <= 35.0]
    if denom_cnt == 0 or cov_pct >= 0.5:
        track_ts = f"{trade_date} 15:00:00" if phase == "CLOSED" else asof
        new_snap = {"ts": track_ts, "all": all_amv_pct, "boards": track_boards}
        if day_snaps and day_snaps[-1].get("ts") == track_ts:
            day_snaps[-1] = new_snap
        else:
            day_snaps.append(new_snap)
    dates_map[date8] = day_snaps
    for old_k in sorted(dates_map)[:-30]:
        dates_map.pop(old_k, None)
    track_doc = {"meta": {"schema_version": "1.0.0", "document_type": "amv_live_sector_track",
                          "generated_at": asof, "producer": "tools/live_collector.py", "source": "eltdx:snapshot+v9(open-source)"},
                 "dates": dates_map}

    intraday_path = p_dir / "intraday.json"
    ex_i = _read_json_optional(intraday_path)
    market_quotes_out = [
        {"code": ts, "name": q.get("name") or nm, "price": round(float(q.get("price") or 0.0), 2),
         "change_pct": round(float(q.get("change_pct") or 0.0), 2), "amount": round(float(q.get("amount") or 0.0), 2),
         "volume": round(float(q.get("vol_shares") or 0.0), 2), "quote_time": q.get("quote_time") or asof, "source": "eltdx:snapshot"}
        for ts, _fc, nm in MAJOR_INDICES if (q := raw_indices.get(ts))
    ]
    forecast_amt = round(total_mkt_amt / day_frac, 2) if day_frac > 0 else total_mkt_amt
    turnover_extra: Dict[str, Any] = {}
    if isinstance(to5 := raw_indices.get("__turnover_5m__"), dict):
        s_today, s_prev = list(to5.get("series_today") or []), list(to5.get("series_prev") or [])
        hm_now = t_now.strftime("%H:%M")
        if total_mkt_amt > 0.0 and (("09:30" <= hm_now <= "11:30") or ("13:00" <= hm_now <= "15:00")):
            pt = {"t": hm_now, "a": round(total_mkt_amt, 2)}
            if s_today and s_today[-1].get("t") == hm_now:
                s_today[-1] = pt
            else:
                s_today.append(pt)
        if s_today:
            turnover_extra["series_today"] = s_today
        if s_prev:
            turnover_extra["series_prev"] = s_prev
            hm_ref = "11:30" if phase == "NOON_BREAK" else ("15:00" if phase == "CLOSED" else hm_now)
            prev_same = _interp_prev_turnover(s_prev, hm_ref)
            prev_full = float(s_prev[-1].get("a") or 0.0)
            if prev_same is not None and prev_same > 0.0:
                turnover_extra.update({
                    "prev_same_time_amount": round(prev_same, 2),
                    "prev_same_time_diff": round(total_mkt_amt - prev_same, 2),
                    "prev_same_time_diff_pct": round((total_mkt_amt / prev_same - 1.0) * 100.0, 4),
                    "prev_time_source": "eltdx-5m",
                })
                if prev_full > 0.0 and phase != "CLOSED":
                    forecast_amt = round(total_mkt_amt * (prev_full / prev_same), 2)
                    turnover_extra["estimate_method"] = "profile"
                    turnover_extra["estimate_note"] = "预估=今日累计×(昨日全天÷昨日同刻)；昨日同刻=昨日5m真值"
    intraday_doc = {
        "meta": {"schema_version": "1.0.0", "document_type": "intraday", "trade_date": trade_date,
                 "generated_at": asof, "producer": "tools/live_collector.py", "source": "eltdx:live-collector"},
        "session": {"date": trade_date, "phase": phase, "state": "MONITORING", "frozen_reason": None, "last_reset_at": None},
        **{k: (ex_i[k] if isinstance(ex_i.get(k), list) else []) for k in ("signals", "strength_snapshots", "env_adjustments", "events", "commands_b")},
        "day_summary": ex_i["day_summary"] if isinstance(ex_i.get("day_summary"), dict) else {"signal_count": 0, "triggered_count": 0, "executed_count": 0, "blocked_count": 0, "latest_at": None},
        "sector_rotation": {"asof": asof, "date": trade_date, "source": "eltdx:l2-open-source", "leaders": leaders, "laggards": laggards},
        "market_quotes": market_quotes_out,
        "market_turnover": {"total_amount": round(total_mkt_amt, 2), "progress": round(day_frac, 4), "estimated": phase != "CLOSED",
                            "source": "eltdx:snapshot", "asof": asof, "forecast_full_day_amount": forecast_amt, **turnover_extra},
        "market_breadth": {"advance": adv, "decline": dec, "flat": flat, "total": adv + dec + flat,
                           **breadth_extra, "source": "eltdx:snapshot", "asof": asof},
    }

    wl_quotes_out = {
        ts: {"price": round(q["price"], 4), "pre_close": round(q["pre_close"], 4), "change_pct": round(q["change_pct"], 4),
             "quote_time": q.get("quote_time"), "volume": round(q["vol_shares"], 2), "amount": round(q["amount"], 2)}
        for ts in wl_ts_codes if (q := stock_quotes.get(ts.split(".")[0]))
    }
    wl_quotes_doc = {"meta": {"schema_version": "1.0.0", "document_type": "watchlist_quotes", "generated_at": asof, "source": "tools/live_collector.py"},
                     "asof": asof, "quotes": wl_quotes_out}

    panic_path = p_dir / "panic_intraday.json"
    ex_p = _read_json_optional(panic_path)
    pts_by_t = {str(pt["t"])[:5]: pt for pt in (ex_p.get("points") or []) if str(ex_p.get("date") or "") == date8 and isinstance(pt, dict) and pt.get("t")}
    for pt in raw_indices.get("__panic_points__") or []:
        if isinstance(pt, dict) and pt.get("t"):
            pts_by_t[str(pt["t"])[:5]] = pt
    hm_cur = t_now.strftime("%H:%M")
    if t_now.weekday() < 5 and (("09:30" <= hm_cur <= "11:30") or ("13:00" <= hm_cur <= "15:00")) and (adv + dec) > 0 and "limit_down" in breadth_extra:
        med_cur = _median_pct_of_quotes(stock_quotes)
        if med_cur is None:
            med_cur = raw_indices.get("__median_880009__")
        if med_cur is not None:
            pts_by_t[hm_cur] = {"t": hm_cur, "up": adv, "down": dec, "limit_down": int(breadth_extra["limit_down"]),
                                "limit_up": int(breadth_extra["limit_up"]), "median_pct": round(float(med_cur), 4)}
    panic_doc = ({"date": date8, "points": [pts_by_t[k] for k in sorted(pts_by_t)][-300:],
                  "meta": {"updated_at": asof, "source": "eltdx:880005+880006+880009"}} if pts_by_t else None)

    if not dry_run:
        _atomic_write_json(p_dir / "amv_live.json", amv_live_doc)
        _atomic_write_json(track_path, track_doc)
        _atomic_write_json(intraday_path, intraday_doc)
        _atomic_write_json(p_dir / "watchlist_quotes.json", wl_quotes_doc)
        if panic_doc is not None:
            _atomic_write_json(panic_path, panic_doc)

    log(f"[live_collector] asof={asof} phase={phase} all_amv_pct={all_amv_pct:+.2f}% adv/dec={adv}/{dec} boards={len(track_boards)} wl={len(wl_quotes_out)} dry_run={dry_run}")
    return {"ok": True, "asof": asof, "phase": phase, "all_amv_pct": all_amv_pct,
            "boards": len(track_boards), "watchlist_quoted": len(wl_quotes_out), "dry_run": dry_run}


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="panel-v2 开源盘中实时采集器（前景单次/循环）")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT))
    ap.add_argument("--panel-dir", default=None)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval", type=float, default=60.0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    data_dir = Path(args.data_dir).expanduser().resolve()
    panel_dir = Path(args.panel_dir).expanduser().resolve() if args.panel_dir else (data_dir / "panel")
    if not args.loop:
        try:
            collect_once(data_dir, panel_dir, dry_run=args.dry_run)
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"[live_collector] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
    interval = max(5.0, float(args.interval))
    print(f"[live_collector] 前台循环启动（interval={interval:.0f}s，Ctrl+C 停止）", flush=True)
    try:
        while True:
            try:
                collect_once(data_dir, panel_dir, dry_run=args.dry_run)
            except Exception as exc:  # noqa: BLE001
                print(f"[live_collector] 本轮失败（下轮重试）：{type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n[live_collector] 收到中断，已停止。")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
