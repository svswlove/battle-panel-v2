#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""sector 双跑字段级 diff：旧 8002 vs 新 8810（只读 GET）。"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date as _date, timedelta
from pathlib import Path
from typing import Any

OLD_BASE, NEW_BASE = "http://127.0.0.1:8002", "http://127.0.0.1:8810"
TOL, MAX_SAMPLES, RETRIES, TIMEOUT = 1e-6, 20, 2, 30
MISSING = "<MISSING>"

LEVELS = ["L2", "L3", "CONCEPT", "INDEX"]
TREE_LEVEL_KEYS = [("l1", "L1"), ("l2", "L2"), ("l3", "L3"), ("concept", "CONCEPT"), ("index", "INDEX")]
TREE_NODE_FIELDS = ["name", "level", "l1", "level_num", "exclude", "is_unmap", "n_members"]
RANK_ROW_FIELDS = ["name", "l1", "amv", "weight", "rank", "amv_pct", "real_pct", "diverge"]
SERIES_SCALARS = [
    "code", "level", "name", "l1", "ma_n", "n_members",
    "real_pct", "amv_pct", "diverge", "flow_calc", "flow_main", "period", "unit",
]
SERIES_ARRAYS = ["dates", "amv", "ma", "weight", "rank"]
SERIES_CODES = [("L2", "881101.TI"), ("L3", "884001.TI"), ("CONCEPT", "885311.TI"), ("INDEX", "000001.SH"), ("L2", "BK9999")]
REF_FIELDS = ["amv_pct", "real_pct", "flow_calc", "flow_main"]


class Client:
    def __init__(self, base: str):
        import requests  # noqa: PLC0415

        self.base = base.rstrip("/")
        self.session = requests.Session()
        self.log: list[dict[str, Any]] = []

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        import requests  # noqa: PLC0415

        url, attempts, last_err = self.base + path, [], "unknown"
        for i in range(RETRIES + 1):
            t0 = time.perf_counter()
            try:
                r = self.session.get(url, params=params, timeout=TIMEOUT)
                attempts.append({"n": i + 1, "status": r.status_code, "ms": round((time.perf_counter() - t0) * 1000, 1)})
                if r.status_code >= 500:
                    last_err = f"HTTP {r.status_code}"
                    if i < RETRIES:
                        time.sleep(0.5 * (i + 1))
                        continue
                    return self._fail(url, params, attempts, last_err, r.text[:400])
                if r.status_code >= 400:
                    return self._fail(url, params, attempts, f"HTTP {r.status_code}", r.text[:400])
                try:
                    body = r.json()
                except ValueError as e:
                    return self._fail(url, params, attempts, f"JSONDecodeError: {e}", r.text[:400])
                self.log.append({"url": url, "params": params, "attempts": attempts, "ok": True})
                return {"ok": True, "data": body, "attempts": attempts}
            except (requests.Timeout, requests.ConnectionError) as e:
                attempts.append({"n": i + 1, "error": type(e).__name__})
                last_err = f"{type(e).__name__}: {e}"
                if i < RETRIES:
                    time.sleep(0.5 * (i + 1))
                    continue
                return self._fail(url, params, attempts, last_err, None)
        return self._fail(url, params, attempts, last_err, None)

    def _fail(self, url, params, attempts, err, body) -> dict[str, Any]:
        self.log.append({"url": url, "params": params, "attempts": attempts, "ok": False, "error": err, "body": body})
        return {"ok": False, "error": err, "attempts": attempts, "body": body}


def field(obj: Any, key: str) -> Any:
    return obj[key] if isinstance(obj, dict) and key in obj else MISSING


def show(v: Any) -> Any:
    return v


def num_equal(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or a == b
    if isinstance(a, int) and isinstance(b, int):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or abs(float(a) - float(b)) <= TOL
    return False


def values_equal(a: Any, b: Any) -> bool:
    if a is MISSING or b is MISSING or a is None or b is None:
        return a is b
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return num_equal(a, b)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(values_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(values_equal(a[k], b[k]) for k in a)
    return a == b


class Collector:
    def __init__(self, name: str, max_samples: int = MAX_SAMPLES):
        self.name, self.max_samples, self.total = name, max_samples, 0
        self.samples: list[dict[str, Any]] = []
        self.missing: list[str] = []
        self.extra: list[str] = []

    def add(self, path: str, old: Any, new: Any, note: str | None = None) -> None:
        self.total += 1
        if len(self.samples) < self.max_samples:
            s: dict[str, Any] = {"path": path, "old": show(old), "new": show(new)}
            if note:
                s["note"] = note
            self.samples.append(s)

    def cmp(self, path: str, old: Any, new: Any, note: str | None = None) -> None:
        if not values_equal(old, new):
            self.add(path, old, new, note)

    def result(self, compared: int, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {
            "class": self.name,
            "status": "pass" if (self.total == 0 and not self.missing and not self.extra) else "fail",
            "compared": compared, "diffs": self.total,
            "missing": self.missing, "extra": self.extra, "samples": self.samples,
        }
        if extra:
            out.update(extra)
        return out


def _err_result(cls_name: str, ro: dict, rn: dict, **extra: Any) -> dict[str, Any]:
    return {"class": cls_name, "status": "error", "error": {"old": ro.get("error"), "new": rn.get("error")},
            "compared": 0, "diffs": 0, "missing": [], "extra": [], "samples": [], **extra}


def _diff_code_rows(col: Collector, prefix: str, lo: list, ln: list, fields: list[str], key_note: str) -> tuple[int, list[str], list[str], int]:
    mo = {str(x.get("code")): x for x in lo if isinstance(x, dict)}
    mn = {str(x.get("code")): x for x in ln if isinstance(x, dict)}
    only_old, only_new, matched = sorted(set(mo) - set(mn)), sorted(set(mn) - set(mo)), sorted(set(mo) & set(mn))
    col.missing.extend(f"{prefix}:{c}" for c in only_old)
    col.extra.extend(f"{prefix}:{c}" for c in only_new)
    compared = 0
    for code in matched:
        for f in fields:
            col.cmp(f"{prefix}[{code}].{f}", field(mo[code], f), field(mn[code], f))
            compared += 1
        if set(mo[code]) != set(mn[code]):
            col.add(f"{prefix}[{code}].__keys__", sorted(mo[code]), sorted(mn[code]), key_note)
            compared += 1
    return compared, only_old, only_new, len(matched)


def flatten_tree(nodes: Any, prefix: str = "tree") -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(nodes, list):
        return out
    for i, n in enumerate(nodes):
        if isinstance(n, dict):
            code = n.get("code", f"#{i}")
            out[f"{prefix}.{code}"] = n
            if isinstance(n.get("children"), list):
                out.update(flatten_tree(n["children"], f"{prefix}.{code}.children"))
    return out


def diff_tree(c_old: Client, c_new: Client) -> dict[str, Any]:
    ro, rn = c_old.get("/api/sector_tree"), c_new.get("/api/p/sector/tree")
    if not ro["ok"] or not rn["ok"]:
        return _err_result("tree", ro, rn)
    o, n = ro["data"], rn["data"]
    col, compared = Collector("tree"), 0
    for k in ("levels", "note"):
        col.cmp(f"tree.{k}", field(o, k), field(n, k))
        compared += 1
    co, cn = field(o, "counts"), field(n, "counts")
    for lv in ("L1", "L2", "L3", "CONCEPT", "INDEX"):
        col.cmp(f"counts.{lv}", field(co, lv), field(cn, lv))
        compared += 1
    ordering, level_report = [], {}
    for key, lv in TREE_LEVEL_KEYS:
        lo = o.get(key) if isinstance(o.get(key), list) else []
        ln = n.get(key) if isinstance(n.get(key), list) else []
        col.cmp(f"{key}.len", len(lo), len(ln))
        c_inc, _, _, matched = _diff_code_rows(col, key, lo, ln, TREE_NODE_FIELDS, "键集合不同")
        compared += 1 + c_inc
        so = [str(x.get("code")) for x in lo if isinstance(x, dict)]
        sn = [str(x.get("code")) for x in ln if isinstance(x, dict)]
        if so != sn and set(so) == set(sn):
            first = next(i for i, (a, b) in enumerate(zip(so, sn)) if a != b)
            ordering.append({"level": lv, "field": key, "same_set": True, "first_mismatch_index": first,
                             "old_at_index": so[first], "new_at_index": sn[first],
                             "old_order_head": so[:10], "new_order_head": sn[:10]})
        level_report[lv] = {"old": len(lo), "new": len(ln), "matched": matched}
    to, tn = flatten_tree(field(o, "tree")), flatten_tree(field(n, "tree"))
    col.missing.extend(f"tree:{k}" for k in sorted(set(to) - set(tn)))
    col.extra.extend(f"tree:{k}" for k in sorted(set(tn) - set(to)))
    for p in sorted(set(to) & set(tn)):
        for f in TREE_NODE_FIELDS:
            col.cmp(f"{p}.{f}", field(to[p], f), field(tn[p], f))
            compared += 1
    return col.result(compared, {"level_nodes": level_report, "ordering_diffs": ordering})


def resolve_common_date(c_old: Client, c_new: Client, want: str) -> dict[str, Any]:
    def n_of(client: Client, path: str, d: str | None) -> int:
        params = {"level": "L2", "period": "1", **({"date": d} if d else {})}
        r = client.get(path, params)
        return int(r["data"].get("n") or 0) if r["ok"] else -1

    if want:
        no, nn = n_of(c_old, "/api/sector_level", want), n_of(c_new, "/api/p/sector/rank", want)
        if no > 0 and nn > 0:
            return {"date": want, "requested": want, "fallback": False, "old_n": no, "new_n": nn}
    ro = c_old.get("/api/sector_level", {"level": "L2", "period": "1"})
    rn = c_new.get("/api/p/sector/rank", {"level": "L2", "period": "1"})
    if not ro["ok"] or not rn["ok"]:
        return {"date": want, "requested": want, "fallback": False, "error": "no-default-date"}
    d_o, d_n = ro["data"].get("date"), rn["data"].get("date")
    if d_o == d_n:
        return {"date": d_o, "requested": want, "fallback": True, "old_latest": d_o, "new_latest": d_n}
    try:
        d0 = _date.fromisoformat(str(d_o))
    except ValueError:
        return {"date": d_o, "requested": want, "fallback": True, "note": "date parse failed"}
    for k in range(1, 11):
        cand = (d0 - timedelta(days=k)).isoformat()
        if n_of(c_old, "/api/sector_level", cand) > 0 and n_of(c_new, "/api/p/sector/rank", cand) > 0:
            return {"date": cand, "requested": want, "fallback": True, "old_latest": d_o, "new_latest": d_n}
    return {"date": d_o, "requested": want, "fallback": True, "error": "no-common-date"}


def diff_rank(c_old: Client, c_new: Client, date: str, period: str) -> dict[str, Any]:
    col, compared, per_level = Collector(f"rank:{period}"), 0, {}
    for lv in LEVELS:
        ro = c_old.get("/api/sector_level", {"level": lv, "date": date, "period": period})
        rn = c_new.get("/api/p/sector/rank", {"level": lv, "date": date, "period": period})
        if not ro["ok"] or not rn["ok"]:
            col.add(f"{lv}.__http__", ro.get("error") or "ok", rn.get("error") or "ok", "请求失败")
            per_level[lv] = {"error": {"old": ro.get("error"), "new": rn.get("error")}}
            continue
        o, n = ro["data"], rn["data"]
        for f in ("date", "level", "period", "n"):
            col.cmp(f"{lv}.{f}", field(o, f), field(n, f))
            compared += 1
        ro_rows, rn_rows = o.get("rows") or [], n.get("rows") or []
        c_inc, only_old, only_new, joined = _diff_code_rows(col, lv, ro_rows, rn_rows, RANK_ROW_FIELDS, "行字段集合不同")
        compared += c_inc
        per_level[lv] = {"old_rows": len(ro_rows), "new_rows": len(rn_rows), "joined": joined,
                         "only_old": only_old[:10], "only_new": only_new[:10]}
    return col.result(compared, {"date": date, "period": period, "levels": per_level})


def diff_series_one(c_old: Client, c_new: Client, level: str, code: str, days: int, period: str) -> dict[str, Any]:
    params = {"code": code, "days": days, "period": period}
    ro, rn = c_old.get("/api/series", params), c_new.get("/api/p/sector/series", params)
    if not ro["ok"] or not rn["ok"]:
        return _err_result(f"series:{code}", ro, rn, level=level)
    o, n = ro["data"], rn["data"]
    col, compared = Collector(f"series:{code}"), 0
    for f in SERIES_SCALARS:
        col.cmp(f"{code}.{f}", field(o, f), field(n, f))
        compared += 1
    if set(o) != set(n):
        col.add(f"{code}.__keys__", sorted(o), sorted(n), "顶层键集合不同")
    for f in SERIES_ARRAYS:
        ao, an = field(o, f), field(n, f)
        if ao is MISSING or an is MISSING:
            col.add(f"{code}.{f}", show(ao), show(an), "数组缺失")
            compared += 1
        elif not isinstance(ao, list) or not isinstance(an, list):
            col.add(f"{code}.{f}", type(ao).__name__, type(an).__name__, "非数组")
            compared += 1
        else:
            if len(ao) != len(an):
                col.add(f"{code}.{f}.__len__", len(ao), len(an), "长度不同")
                compared += 1
            for i in range(min(len(ao), len(an))):
                col.cmp(f"{code}.{f}[{i}]", ao[i], an[i])
                compared += 1
    return col.result(compared, {"level": level, "code": code, "days": days, "period": period})


def diff_series(c_old: Client, c_new: Client, days: int, period: str, full: bool = False,
                codes: list[tuple[str, str]] | None = None) -> dict[str, Any]:
    pairs = codes if codes is not None else SERIES_CODES
    return merge_parts(f"series:period={period}" + (":full" if full else ""),
                       [diff_series_one(c_old, c_new, lv, code, days, period) for lv, code in pairs])


def all_codes(c_old: Client, date: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for lv in LEVELS:
        r = c_old.get("/api/sector_level", {"level": lv, "date": date, "period": "1"})
        if r["ok"]:
            out.extend((lv, str(row["code"])) for row in (r["data"].get("rows") or []) if row.get("code"))
    return out


def oracle_series(c_old: Client, code: str, date: str, period: str) -> dict[str, Any]:
    r = c_old.get("/api/board_flow", {"date": date, "period": period})
    if not r["ok"]:
        return {"ok": False, "error": r.get("error")}
    d = r["data"]
    vals = {f: (d.get(f).get(code) if isinstance(d.get(f), dict) else None) for f in REF_FIELDS}
    return {"ok": True, "date": d.get("date"), "from_date": d.get("from_date"),
            "period": d.get("period"), "n_days": d.get("n_days"), "values": vals}


def _payload_key(resp: dict[str, Any]) -> str:
    body = resp.get("data") if isinstance(resp, dict) and "data" in resp else resp
    return json.dumps(body, sort_keys=True, ensure_ascii=False, default=str)


def _period_echo(resp: dict[str, Any]) -> Any:
    if not isinstance(resp, dict):
        return None
    if "period" in resp:
        return resp["period"]
    return resp["data"].get("period") if isinstance(resp.get("data"), dict) else None


def classify_series_diff(field_name: str, old_val: Any, new_val: Any, ref: dict[str, Any] | None,
                         requested_period: str | None = None) -> str:
    if not ref or not ref.get("ok"):
        return "unexplained"
    leaf, v = field_name.rsplit(".", 1)[-1], ref["values"]
    target: Any = v.get(leaf)
    if target is None and leaf == "diverge":
        a, r = v.get("amv_pct"), v.get("real_pct")
        if isinstance(a, (int, float)) and isinstance(r, (int, float)):
            target = round(a - r, 2)
    elif target is None and leaf == "period" and requested_period is not None:
        target = int(requested_period) if str(requested_period).isdigit() else requested_period
    if target is not None and values_equal(new_val, target) and not values_equal(old_val, target):
        return "attributable"
    return "unexplained"


def merge_parts(name: str, parts: list[dict[str, Any]]) -> dict[str, Any]:
    total = sum(p.get("diffs", 0) for p in parts)
    compared = sum(p.get("compared", 0) for p in parts)
    missing = [m for p in parts for m in p.get("missing", [])]
    extra = [x for p in parts for x in p.get("extra", [])]
    samples = [s for p in parts for s in p.get("samples", [])][:MAX_SAMPLES]
    errors = [{"part": p.get("class"), "error": p.get("error")} for p in parts if p.get("status") == "error"]
    status = "error" if errors else ("pass" if (total == 0 and not missing and not extra) else "fail")
    return {
        "class": name, "status": status, "compared": compared, "diffs": total,
        "missing": missing, "extra": extra, "samples": samples,
        "parts": [{k: p.get(k) for k in ("class", "status", "compared", "diffs", "level", "code", "period")} for p in parts],
        "details": [{k: v for k, v in p.items() if k != "samples"} for p in parts],
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="sector 双跑字段级 diff（旧 8002 vs 新 8810）")
    ap.add_argument("--date", default="2026-10-21")
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--old", default=OLD_BASE)
    ap.add_argument("--new", default=NEW_BASE)
    ap.add_argument("--out", default=str(here / "sector_diff_result.json"))
    ap.add_argument("--full-series", action="store_true")
    ap.add_argument("--rank-periods", default="1")
    ap.add_argument("--rank-dates", default="")
    args = ap.parse_args(argv)

    c_old, c_new = Client(args.old), Client(args.new)
    tree = diff_tree(c_old, c_new)
    dinfo = resolve_common_date(c_old, c_new, args.date)
    date = dinfo["date"]
    rank_periods = [p.strip() for p in args.rank_periods.split(",") if p.strip()]
    rank = merge_parts("rank", [diff_rank(c_old, c_new, date, p) for p in rank_periods])
    rank["date"] = date
    extra_dates = [d.strip() for d in args.rank_dates.split(",") if d.strip()]
    if extra_dates:
        rank["extra_dates"] = merge_parts("rank:extra_dates", [diff_rank(c_old, c_new, dt, "1") for dt in extra_dates])
    pairs = all_codes(c_old, date) if args.full_series else SERIES_CODES
    series = diff_series(c_old, c_new, args.days, "1", full=args.full_series, codes=pairs)

    sweep_parts, sweep_meta = [], []
    for p in ("1", "3", "5", "10", "20"):
        part = diff_series_one(c_old, c_new, "L2", "881101.TI", args.days, p)
        sweep_parts.append(part)
        ro = c_old.get("/api/series", {"code": "881101.TI", "days": args.days, "period": p})
        rn = c_new.get("/api/p/sector/series", {"code": "881101.TI", "days": args.days, "period": p})
        eo = ro["data"].get("period") if ro["ok"] else None
        en = rn["data"].get("period") if rn["ok"] else None
        sweep_meta.append({
            "requested_period": p, "old_period_echo": eo, "new_period_echo": en,
            "old_side_period_collapse": str(eo) != p,
            "old_amv_pct": ro["data"].get("amv_pct") if ro["ok"] else None,
            "new_amv_pct": rn["data"].get("amv_pct") if rn["ok"] else None,
            "old_flow_calc": ro["data"].get("flow_calc") if ro["ok"] else None,
            "new_flow_calc": rn["data"].get("flow_calc") if rn["ok"] else None,
            "diffs": part.get("diffs", 0),
        })
    sweep = merge_parts("series:period_sweep", sweep_parts)
    sweep["period_echo"] = sweep_meta
    days_meta = {
        tag: {
            "default_len": len(r1["data"].get("dates", [])) if (r1 := cl.get(pth, {"code": "881101.TI"}))["ok"] else None,
            "days500_len": len(r2["data"].get("dates", [])) if (r2 := cl.get(pth, {"code": "881101.TI", "days": 500}))["ok"] else None,
        }
        for tag, cl, pth in (("old", c_old, "/api/series"), ("new", c_new, "/api/p/sector/series"))
    }
    days_meta["note"] = "旧默认 80 无上限；新默认 60 上限 250（行为差异，非字段差异）"

    explained = unexplained_sweep = 0
    attribution_rows, collapse_proof = [], {}
    for m in sweep_meta:
        p = str(m["requested_period"])
        if p != "1":
            try:
                r1 = c_old.get("/api/series", {"code": "881101.TI", "days": 60, "period": 1})
                rp = c_old.get("/api/series", {"code": "881101.TI", "days": 60, "period": p})
                collapse_proof[p] = bool(_payload_key(r1) == _payload_key(rp) and str(_period_echo(r1)) == "1" and str(_period_echo(rp)) == "1")
            except Exception:  # noqa: BLE001
                collapse_proof[p] = False
        part = next((x for x in sweep_parts if x.get("period") == p), None)
        ref = oracle_series(c_old, "881101.TI", date, p)
        samples = (part or {}).get("samples", [])
        pe = pu = 0
        for s in samples:
            s["attribution"] = classify_series_diff(s["path"], s["old"], s["new"], ref, p)
            pe += int(s["attribution"] == "attributable")
            pu += int(s["attribution"] != "attributable")
        over = max(0, m["diffs"] - len(samples))
        if collapse_proof.get(p):
            for s in samples:
                if s.get("attribution") != "attributable":
                    s["attribution"] = "old_side_period_collapse"
                    pu -= 1
                    pe += 1
            pe += over
            m["old_side_period_collapse"] = True
        else:
            pu += over
        explained += pe
        unexplained_sweep += pu
        m.update({"explained": pe, "unexplained": pu, "oracle": ref})
        attribution_rows.append({
            "requested_period": p, "diffs": m["diffs"], "attributable_to_old_series": pe,
            "unexplained": pu, "oracle_source": "old 8002 /api/board_flow (独立于 series 的 period 传递)",
            "old_side_period_collapse": bool(collapse_proof.get(p)),
            "oracle_values": ref.get("values") if ref.get("ok") else None,
        })
    sweep["attribution"] = attribution_rows

    main_classes = [tree, rank, series]
    main_diffs = sum(c["diffs"] for c in main_classes)
    main_missing = sum(len(c["missing"]) for c in main_classes)
    main_extra = sum(len(c["extra"]) for c in main_classes)
    errors = [c["class"] for c in main_classes if c.get("status") == "error"]
    verdict = ("ERROR" if errors else "PASS" if (main_diffs == main_missing == main_extra == unexplained_sweep == 0)
               else "PARTIAL" if (main_diffs == main_missing == main_extra == 0) else "FAIL")
    result = {
        "meta": {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "old_base": args.old, "new_base": args.new,
            "date_requested": args.date, "date_used": date, "date_fallback": dinfo.get("fallback"),
            "date_info": dinfo, "days": args.days, "tol": TOL, "retries": RETRIES, "timeout_s": TIMEOUT,
            "series_codes": [{"level": lv, "code": c} for lv, c in SERIES_CODES],
            "series_full_scan": bool(args.full_series), "series_codes_scanned": len(pairs),
            "days_behavior": days_meta, "rank_levels": LEVELS, "rank_periods": rank_periods,
            "rank_extra_dates": extra_dates,
        },
        "verdict": verdict,
        "summary": {
            "main_diffs": main_diffs, "main_missing": main_missing, "main_extra": main_extra,
            "series_sweep_diffs": sweep["diffs"], "series_sweep_attributed_to_old_series": explained,
            "series_sweep_unexplained": unexplained_sweep, "errors": errors,
        },
        "classes": {"tree": tree, "rank": rank, "series": series, "series_period_sweep": sweep},
        "http_log": {"old": c_old.log, "new": c_new.log},
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"VERDICT: {verdict} -> {out}")
    return 0 if verdict == "PASS" else (1 if verdict == "FAIL" else 2)


if __name__ == "__main__":
    raise SystemExit(main())
