# -*- coding: utf-8 -*-
"""K 线右侧「概览」增强聚合模块（F10 精选画像、真流通盘、分红股息、机构底牌、90 天解禁排雷与回放防未来隔离）。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import contextlib
import re
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_CM = load_sibling_module(__file__, __package__ or "", "kline", "chips_meta")
_F10 = load_sibling_module(__file__, __package__ or "", "kline", "f10")

OV_BUDGET, OV_TTL = 10.0, 86400.0
_ov_cache: Dict[Any, Any] = {}
_OV_LOCK = threading.Lock()
_DIV_RE = re.compile(r"(?:每\s*)?(\d+)\s*股?[^0-9派]*派(?:发现金红利|现金|息)?\s*([0-9]+(?:\.[0-9]+)?)\s*元")

_OV_EMPTY: Dict[str, Any] = {
    "region": None, "positioning": None, "main_biz": None, "top_product": None,
    "broad_indices": [], "controller": None,
    "float_shares": None, "free_float": None, "total_shares": None,
    "report_date": None, "announce_date": None,
    "roe": None, "deduct_yoy": None, "rev_yoy": None, "net_yoy": None,
    "gross_margin": None, "debt_ratio": None, "ocf_ps": None, "ocf_total": None,
    "pe_ttm_fb": None, "pb_fb": None, "div_ps_ttm": None, "div_yield_pit": None, "div_plan": None,
    "inst": None, "smart_tags": [], "next_unlock": None,
}


def reset() -> None:
    with _OV_LOCK:
        _ov_cache.clear()


def _ov_cache_name(glb: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(glb or "").strip()) or "_"
    return f"f10_ov_{safe}"[:64]


def _ov_disk_load(ctx: Any, glb: str) -> Optional[Dict[str, Any]]:
    doc = _C._safe_call(ctx, "cache_read", _ov_cache_name(glb))
    if not isinstance(doc, dict) or str(doc.get("trade_date") or "") != _F10._today_str(ctx):
        return None
    payload = doc.get("payload")
    return dict(payload) if isinstance(payload, dict) else None


def _ov_disk_save(ctx: Any, glb: str, payload: Dict[str, Any]) -> None:
    _C._safe_call(ctx, "cache_write", _ov_cache_name(glb), {
        "glb": glb,
        "trade_date": _F10._today_str(ctx),
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "payload": payload,
    })


def _parse_date_obj(raw: Any) -> Optional[date]:
    d8 = _C._d8(raw)
    if len(d8) != 8:
        return None
    try:
        return date(int(d8[:4]), int(d8[4:6]), int(d8[6:8]))
    except ValueError:
        return None


def _rows_of(resp: Any, idx: int = 0) -> List[Dict[str, Any]]:
    tables = list(getattr(resp, "result_sets", None) or ())
    if idx < len(tables) and getattr(tables[idx], "rows", None):
        return [dict(r) for r in tables[idx].rows if isinstance(r, dict)]
    if idx == 0 and getattr(resp, "rows", None):
        return [dict(r) for r in resp.rows if isinstance(r, dict)]
    return []


def _clean_region(raw: Any) -> Optional[str]:
    s = str(raw or "").strip()
    if not s:
        return None
    parts = [re.sub(r"(省|自治区|壮族|回族|维吾尔|特别行政区)$", "", p.strip()) for p in re.split(r"[-—/·\s]+", s) if p.strip()]
    if not parts:
        return None
    if len(parts) >= 2:
        city = re.sub(r"市$", "", parts[1])
        return parts[0] if (not city or city == parts[0]) else f"{parts[0]}·{city}"
    return re.sub(r"市$", "", parts[0]) or parts[0]


def _parse_digest_profile(resp: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    t0, t1, t4, t6, t8 = (_rows_of(resp, i) for i in (0, 1, 4, 6, 8))
    if t0:
        r0 = t0[0]
        if gsdw := str(r0.get("gsdw") or "").strip():
            out["positioning"] = gsdw
        out["roe"] = _C._f(r0.get("jqjzcsyl"))
        if jjrq := _F10._f10_date(r0.get("jjrq")):
            out["_jjrq_hint"] = jjrq
    if t1 and (mb := str(t1[0].get("T017") or "").strip()):
        out["main_biz"] = mb
    if t4:
        r4 = t4[0]
        out.update(
            report_date=_F10._f10_date(r4.get("bgq")),
            deduct_yoy=_C._f(r4.get("kfjlrtbzzl")),
            rev_yoy=_C._f(r4.get("yysrtbzzl")),
            net_yoy=_C._f(r4.get("gmjlrtbzzl")),
            gross_margin=_C._f(r4.get("mll")),
            debt_ratio=_C._f(r4.get("zcfzl")),
            ocf_ps=_C._f(r4.get("mgjjxjl")),
        )
    if t6:
        r6 = t6[0]
        out.update(
            pe_ttm_fb=_C._f(r6.get("sylttm")),
            pb_fb=_C._f(r6.get("sjl")),
            total_shares=_C._f(r6.get("zgb")),
            _circ_shares_fb=_C._f(r6.get("ltag")),
        )
    if out.get("roe") is None and t8:
        out["roe"] = _C._f(t8[0].get("pjgdsyll"))
    return out


def _parse_company_profile0(resp: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    t0, t1 = _rows_of(resp, 0), _rows_of(resp, 1)
    if t0:
        r0 = t0[0]
        if reg := _clean_region(r0.get("T038")):
            out["region"] = reg
        if bk := str(r0.get("bkzs") or "").strip():
            out["broad_indices"] = [x.strip() for x in re.split(r"[,，;；]+", bk) if x.strip()][:4]
        if ctrl := str(r0.get("glxx") or "").strip():
            out["controller"] = ctrl[:24]
        if mb := str(r0.get("T017") or "").strip():
            out.setdefault("main_biz", mb)
    if t1:
        valid_t1 = [
            r for r in t1
            if (nm0 := str(r.get("N002") or "").strip())
            and not any(skip in nm0 for skip in ("其他", "合计", "总计", "补充"))
        ]
        if valid_t1:
            best = max(valid_t1, key=lambda r: _C._f(r.get("N004")) or -1.0)
            nm = str(best.get("N002") or "").strip()
            raw_sh = _C._f(best.get("N004"))
            pct = (raw_sh * 100.0 if 0 < raw_sh <= 1.0 else raw_sh) if raw_sh is not None else None
            out["top_product"] = f"{nm}({pct:.0f}%)" if (pct is not None and pct > 0) else nm
    return out


def _parse_institutions(resp: Any) -> Optional[Dict[str, Any]]:
    rows = _rows_of(resp, 0)
    if not rows:
        return None
    ordered = sorted((r for r in rows if _F10._f10_date(r.get("T002"))), key=lambda r: str(_F10._f10_date(r.get("T002"))), reverse=True)
    if not ordered:
        return None
    r0 = ordered[0]
    cnt, fpct = _C._f(r0.get("T003")), _C._f(r0.get("T008"))
    if cnt is None and fpct is None:
        return None
    c_chg, p_chg = _C._f(r0.get("T004")), _C._f(r0.get("T010"))
    return {
        "date": _F10._f10_date(r0.get("T002")),
        "count": int(round(cnt)) if cnt is not None else None,
        "count_chg": int(round(c_chg)) if c_chg is not None else None,
        "float_pct": round(fpct, 2) if fpct is not None else None,
        "pct_chg": round(p_chg, 2) if p_chg is not None else None,
    }


def _parse_smart_tags(resp: Any) -> List[str]:
    rows = _rows_of(resp, 1)
    if not rows:
        return []
    dated = [(d, r) for r in rows if (d := _F10._f10_date(r.get("rq")))]
    if not dated:
        return []
    reg_dates = [d for d, r in dated if str(r.get("isbgq") or "") == "1"]
    target_rq = max(reg_dates) if reg_dates else max(d for d, _ in dated)
    cur = [r for d, r in dated if d == target_rq]
    if any(str(r.get("isbgq") or "") == "1" for r in cur):
        cur = [r for r in cur if str(r.get("isbgq") or "") == "1"]
    cur = cur[:12]
    has_state, has_ssf, has_qfii, has_ins, fund_n, priv_n, nat_n = False, False, False, False, 0, 0, 0
    for r in cur:
        nm, lb = str(r.get("gd") or ""), str(r.get("lb") or "")
        if any(k in nm for k in ("中央汇金", "中国证券金融", "汇金资管", "国新投资", "诚通金控")):
            has_state = True
        if "社保" in lb or "养老" in lb or "全国社保" in nm or "基本养老保险" in nm:
            has_ssf = True
        elif "QFII" in lb.upper():
            has_qfii = True
        elif "保险" in lb:
            has_ins = True
        elif "私募" in lb:
            priv_n += 1
        elif "基金" in lb:
            fund_n += 1
        elif "自然人" in lb or "个人" in lb:
            nat_n += 1
    tags: List[str] = []
    if has_state:
        tags.append("国家队")
    if has_ssf:
        tags.append("社保养老")
    if has_qfii:
        tags.append("QFII")
    if has_ins:
        tags.append("险资")
    if fund_n >= 2:
        tags.append(f"公募×{fund_n}")
    elif fund_n == 1:
        tags.append("公募持仓")
    if priv_n >= 1:
        tags.append("私募持仓")
    if nat_n >= 3 and len(tags) < 4:
        tags.append(f"牛散×{nat_n}")
    return tags[:5]


def _parse_unlock(resp: Any, today_dt: date, hint_date: Optional[str] = None, float_shares: Optional[float] = None) -> Optional[Dict[str, Any]]:
    rows = _rows_of(resp, 0)
    cands: List[Dict[str, Any]] = []
    fsh = float_shares if (float_shares and float_shares > 0) else None
    for r in rows:
        dt = _parse_date_obj(r.get("T003"))
        if dt is None:
            continue
        days = (dt - today_dt).days
        if -3 <= days <= 180:
            sh_wan, tot_wan = _C._f(r.get("T004")), _C._f(r.get("T010"))
            fpct: Optional[float] = None
            basis: Optional[str] = None
            if sh_wan and sh_wan > 0:
                if fsh:
                    fpct, basis = round((sh_wan * 10000.0) / fsh * 100.0, 2), "float"
                elif tot_wan and tot_wan > 0:
                    fpct, basis = round(sh_wan / tot_wan * 100.0, 2), "total"
            cands.append({
                "date": dt.strftime("%Y-%m-%d"),
                "days": days,
                "shares_wan": round(sh_wan, 2) if sh_wan is not None else None,
                "float_pct": fpct,
                "pct_basis": basis,
                "kind": str(r.get("T006") or "").strip() or None,
                "status": str(r.get("T012") or "").strip() or None,
            })
    if cands:
        cands.sort(key=lambda x: (x["days"] < 0, abs(x["days"])))
        return cands[0]
    if hint_date and (hdt := _parse_date_obj(hint_date)) is not None:
        days = (hdt - today_dt).days
        if -3 <= days <= 180:
            return {"date": hdt.strftime("%Y-%m-%d"), "days": days, "shares_wan": None, "float_pct": None, "pct_basis": None, "kind": "限售解禁", "status": None}
    return None


def _parse_dividend_ttm(resp: Any, today_dt: date) -> Dict[str, Any]:
    rows = _rows_of(resp, 0)
    if not rows:
        return {"div_ps_ttm": None, "div_plan": None}
    win_lo = today_dt - timedelta(days=365)
    by_slot: Dict[str, tuple[str, float]] = {}
    latest_plan: Optional[str] = None
    q_map = {"03-31": "Q1", "06-30": "Q2", "09-30": "Q3", "12-31": "Q4"}
    for idx, r in enumerate(rows):
        plan_txt = str(r.get("T004") or "").strip()
        status_txt = str(r.get("T036") or "").strip()
        if idx == 0 and plan_txt and "不分配" not in plan_txt:
            latest_plan = f"{_F10._f10_date(r.get('rq')) or ''} {plan_txt}（{status_txt or '方案'}）".strip()
        if not plan_txt or "不分配" in plan_txt or any(bad in status_txt for bad in ("未通过", "取消", "停止", "废止")):
            continue
        m = _DIV_RE.search(plan_txt)
        if not m:
            continue
        base_sh, cash = float(m.group(1)), float(m.group(2))
        if base_sh <= 0 or cash <= 0:
            continue
        ex_dt = _parse_date_obj(r.get("T021")) or _parse_date_obj(r.get("T023"))
        ann_dt = _parse_date_obj(r.get("T003"))
        implemented = (ex_dt is not None and ex_dt <= today_dt) or ("实施" in status_txt and ex_dt is None and ann_dt is not None and ann_dt <= today_dt)
        ref_dt = ex_dt or ann_dt
        if not implemented or ref_dt is None or not (win_lo <= ref_dt <= today_dt):
            continue
        ps = cash / base_sh
        rq_str = _F10._f10_date(r.get("rq")) or ""
        md = rq_str[5:10] if len(rq_str) == 10 else ""
        slot = q_map[md] if md in q_map else f"ex:{ref_dt.strftime('%Y-%m-%d')}"
        prev = by_slot.get(slot)
        key_date = rq_str or ref_dt.strftime("%Y-%m-%d")
        if prev is None or key_date > prev[0]:
            by_slot[slot] = (key_date, ps)
    total_ps = round(sum(v[1] for v in by_slot.values()), 4) if by_slot else None
    return {"div_ps_ttm": total_ps, "div_plan": latest_plan}


def _build_replay_pit_overview(ctx: Any, code: str) -> Dict[str, Any]:
    sim_dt = _C._sim_now(ctx)
    as_of_d8 = sim_dt.strftime("%Y%m%d")
    float_at, _ = _CM.float_shares_timeline(ctx, code)
    fsh = float_at(as_of_d8)
    out: Dict[str, Any] = {
        **_OV_EMPTY, "ok": True, "code": code, "asof": _C._sim_now_str(ctx), "fetched_at": None,
        "sim_replay": True, "sim_sealed": True, "source": "sim:pit_veiled", "errors": [],
        "float_shares": fsh,
    }
    fin_rows = _C._db_rows(
        ctx, _C.LOCAL_DAILY_DB,
        "SELECT report_date, announce_time, roe, rev_growth, gross_margin, net_growth, ocf "
        "FROM fundamental WHERE ts_code=? ORDER BY report_date DESC LIMIT 1",
        (code,),
    )
    if fin_rows:
        rd, ad, roe, rev_g, gm, net_g, ocf = fin_rows[0]
        out.update(
            report_date=_F10._f10_date(rd),
            announce_date=_F10._f10_date(ad),
            roe=_C._r(roe, 2),
            rev_yoy=_C._r(rev_g, 2),
            gross_margin=_C._r(gm, 2),
            net_yoy=_C._r(net_g, 2),
            ocf_total=_C._f(ocf),
        )
    ext_rows = _C._db_rows(
        ctx, _C.LOCAL_DAILY_DB,
        "SELECT trade_date, static_pe_ttm, div_yield, free_ltgb "
        "FROM fundamental_extra WHERE ts_code=? AND trade_date<=? ORDER BY trade_date DESC LIMIT 1",
        (code, as_of_d8),
    )
    if ext_rows:
        td, pe_pit, div_pit, free_wan = ext_rows[0]
        td_dt, cur_dt = _parse_date_obj(td), sim_dt.date()
        if td_dt is not None and 0 <= (cur_dt - td_dt).days <= 15:
            out["pe_ttm_fb"] = _C._r(pe_pit, 2)
            out["div_yield_pit"] = _C._r(div_pit, 2)
            if (fw := _C._f(free_wan)) and fw > 0:
                out["free_float"] = round(fw * 10000.0, 2)
    kl_rows = _C._db_rows(
        ctx, _C.LOCAL_DAILY_DB,
        "SELECT close FROM kline WHERE ts_code=? AND trade_date<=? ORDER BY trade_date DESC LIMIT 1",
        (code, as_of_d8),
    )
    if kl_rows and fsh and fsh > 0 and (px_pit := _C._f(kl_rows[0][0])) and px_pit > 0:
        out["float_mcap_pit"] = round(px_pit * fsh, 2)
    return out


def build_overview(ctx: Any, ts_code: str, force: bool = False) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        spec = _GB.resolve_global(ctx, ts_code) or {}
        return {**_OV_EMPTY, "ok": True, "code": str(spec.get("code") or ts_code), "global_index": True, "asof": _C._sim_now_str(ctx), "fetched_at": None, "sim_replay": _C._is_sim_replay(ctx), "sim_sealed": False, "source": "global_index", "errors": []}
    code = _C._req_ts(ctx, ts_code)
    if _C._is_broad_index(ctx, code):
        return {**_OV_EMPTY, "ok": True, "code": code, "broad_index": True, "asof": _C._sim_now_str(ctx), "fetched_at": None, "sim_replay": _C._is_sim_replay(ctx), "sim_sealed": False, "source": "broad_index", "errors": []}
    if _C._is_sim_replay(ctx):
        return _build_replay_pit_overview(ctx, code)

    glb, day8 = _C._glb(ctx, code), _F10._today_str(ctx)
    mem_key = (glb, day8)
    _, latest_fsh = _CM.float_shares_timeline(ctx, code)
    free_ff = _C._f(_C._safe_call(getattr(ctx, "quotes", None), "free_float", glb))
    free_val = free_ff if (free_ff and free_ff > 0) else None

    if not force and (hit := _C._ttl_get(_ov_cache, _OV_LOCK, mem_key, None, None, deepcopy=True)) is not None:
        hit["float_shares"] = latest_fsh or hit.get("float_shares")
        hit["free_float"] = free_val or hit.get("free_float")
        return hit
    if not force and (disk := _ov_disk_load(ctx, glb)) is not None:
        out_d = {**_OV_EMPTY, **disk, "code": code, "ok": True, "sim_replay": False, "sim_sealed": False}
        out_d["float_shares"] = latest_fsh or out_d.get("float_shares")
        out_d["free_float"] = free_val or out_d.get("free_float")
        _C._ttl_put(_ov_cache, _OV_LOCK, 64, mem_key, None, None, out_d, OV_TTL, deepcopy=True)
        return out_d

    no_proxy, call_fn = _F10._quote_transport(ctx)
    out: Dict[str, Any] = {
        **_OV_EMPTY, "ok": True, "code": code, "asof": _C._now_str(), "fetched_at": None,
        "sim_replay": False, "sim_sealed": False, "source": "eltdx:f10(overview)", "errors": [],
        "float_shares": latest_fsh, "free_float": free_val,
    }
    if not callable(call_fn):
        out["errors"] = ["F10Client_unavailable"]
        return out

    errors: List[str] = []
    deadline = time.monotonic() + OV_BUDGET
    today_dt = _parse_date_obj(_F10._today_str(ctx)) or datetime.now().date()

    err_lock = threading.Lock()

    def _invoke(fn_name: str, *a: Any, **kw: Any) -> Any:
        try:
            return call_fn(fn_name, *a, **kw)
        except Exception:
            if callable(no_proxy):
                with no_proxy():
                    return call_fn(fn_name, *a, **kw)
            raise

    def _step(name: str, fn: Any) -> Any:
        if time.monotonic() > deadline:
            with err_lock:
                if "budget_exhausted" not in errors:
                    errors.append("budget_exhausted")
            return None
        try:
            return fn()
        except Exception:  # noqa: BLE001
            with err_lock:
                errors.append(name)
            return None

    jjrq_hint: Optional[str] = None
    if dp := _step("digest_profile", lambda: _parse_digest_profile(_invoke("digest", glb, section="profile"))):
        jjrq_hint = dp.pop("_jjrq_hint", None)
        circ_fb = dp.pop("_circ_shares_fb", None)
        out.update({k: v for k, v in dp.items() if v is not None})
        if out["float_shares"] is None and circ_fb and circ_fb > 0:
            out["float_shares"] = circ_fb
    eff_fsh = _C._f(out.get("float_shares"))
    tasks = {
        "cp": lambda: _step("company_profile", lambda: _parse_company_profile0(_invoke("company_profile", glb, section="0"))),
        "ins": lambda: _step("institutions", lambda: _parse_institutions(_invoke("shareholders", glb, section="institutions"))),
        "stags": lambda: _step("top_circulating", lambda: _parse_smart_tags(_invoke("shareholders", glb, section="top_circulating"))),
        "unl": lambda: _step("restricted", lambda: _parse_unlock(_invoke("capital_structure", glb, section="restricted"), today_dt, jjrq_hint, eff_fsh)),
        "dv": lambda: _step("dividend", lambda: _parse_dividend_ttm(_invoke("dividend_financing", glb, section="fh"), today_dt)),
    }
    res_map: Dict[str, Any] = {}
    pool = ThreadPoolExecutor(max_workers=5)
    try:
        futs = {k: pool.submit(fn) for k, fn in tasks.items()}
        for k, f in futs.items():
            rem = max(0.05, deadline - time.monotonic())
            try:
                res_map[k] = f.result(timeout=rem)
            except Exception:  # noqa: BLE001
                res_map[k] = None
                with err_lock:
                    if "budget_exhausted" not in errors:
                        errors.append("budget_exhausted")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    if cp := res_map.get("cp"):
        for k, v in cp.items():
            if v and (not out.get(k)):
                out[k] = v
    if ins := res_map.get("ins"):
        out["inst"] = ins
    if stags := res_map.get("stags"):
        out["smart_tags"] = stags
    if unl := res_map.get("unl"):
        out["next_unlock"] = unl
    elif jjrq_hint and (unl_fb := _parse_unlock(None, today_dt, jjrq_hint, eff_fsh)):
        out["next_unlock"] = unl_fb
    if dv := res_map.get("dv"):
        out.update(div_ps_ttm=dv.get("div_ps_ttm"), div_plan=dv.get("div_plan"))

    out["errors"] = errors
    out["fetched_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    has_f10_data = any(out.get(k) for k in ("region", "positioning", "main_biz", "roe", "inst", "smart_tags", "div_ps_ttm", "next_unlock"))
    if has_f10_data:
        _C._ttl_put(_ov_cache, _OV_LOCK, 64, mem_key, None, None, out, OV_TTL, deepcopy=True)
        if not errors:
            _ov_disk_save(ctx, glb, out)
    return out
