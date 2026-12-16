# -*- coding: utf-8 -*-
"""全A指数 880008 日线 · 位置维度底座（vipdoc 历史 + eltdx 补当日）。"""
from __future__ import annotations

import argparse, json, os, struct, sys
from datetime import datetime
from pathlib import Path
from typing import Any

PANEL_DIR = Path(__file__).resolve().parents[2]
_ep = lambda k, d: Path(os.environ[k]).expanduser().resolve() if os.environ.get(k) else d
WS = _ep("PANEL_V2_WS", PANEL_DIR.parents[1])
_OUT_ROOT = _ep("PANEL_V2_OUT_DIR", WS / "data" / "panel_v2")
OUT_DIR = _OUT_ROOT / "thermometer"
SERIES_FILE = OUT_DIR / "index_880008_series.json"
CODE, ELTDX_COUNT = "880008", 800
VIPDOC = Path(os.environ.get("DSH_880008_VIPDOC", r"C:\new_tdx_zyb\zd_zyb\vipdoc"))
REC = struct.Struct("<IIIIIfII")


def parse_day(path: Path) -> list[dict[str, Any]]:
    raw, size = path.read_bytes(), REC.size
    return sorted(
        (
            {"date": str(d), "open": o / 100.0, "high": h / 100.0, "low": l / 100.0,
             "close": c / 100.0, "amount": float(amt), "vol": int(vol), "source": "vipdoc"}
            for i in range(len(raw) // size)
            for d, o, h, l, c, amt, vol, _ in (REC.unpack_from(raw, i * size),) if d
        ),
        key=lambda r: r["date"],
    )


def fetch_eltdx(count: int = ELTDX_COUNT) -> list[dict[str, Any]]:
    from eltdx import TdxClient  # noqa: PLC0415
    series = TdxClient().bars.get("sh" + CODE, period="day", count=count)
    out = []
    for b in getattr(series, "bars", ()) or ():
        t = getattr(b, "time", None)
        day = t.strftime("%Y%m%d") if hasattr(t, "strftime") else str(getattr(b, "date", ""))
        if day:
            out.append({
                "date": day, "open": float(getattr(b, "open", 0) or 0), "high": float(getattr(b, "high", 0) or 0),
                "low": float(getattr(b, "low", 0) or 0), "close": float(getattr(b, "close", 0) or 0),
                "amount": float(getattr(b, "amount", 0) or 0), "vol": int(getattr(b, "vol", 0) or 0), "source": "eltdx",
            })
    return sorted(out, key=lambda r: r["date"])


def merge(vip: list[dict[str, Any]], tail: list[dict[str, Any]]) -> dict[str, Any]:
    by_date, overlap = {r["date"]: r for r in vip}, []
    for r in tail:
        old = by_date.get(r["date"])
        if old is not None and old.get("close") and r.get("close"):
            overlap.append(abs(float(old["close"]) - float(r["close"])))
        by_date[r["date"]] = r
    return {"series": [by_date[d] for d in sorted(by_date)], "overlap_n": len(overlap), "overlap_max_diff": round(max(overlap), 4) if overlap else None}


def drop_live_bar(series: list[dict[str, Any]]) -> list[dict[str, Any]]:
    now = datetime.now()
    if series and str(series[-1].get("date") or "") == now.strftime("%Y%m%d") and (now.hour, now.minute) < (15, 5):
        print(f"丢弃未收盘的今日根：{series[-1]['date']}（当前 {now.strftime('%H:%M')}，15:05 前不算完成日）")
        return series[:-1]
    return series


def main() -> int:
    ap = argparse.ArgumentParser(description="880008 全A指数日线：vipdoc 历史 + eltdx 尾部")
    for opt, kw in (("--dry-run", {"action": "store_true"}), ("--vipdoc", {"default": str(VIPDOC)}), ("--data-dir", {"default": None}), ("--out", {"default": None})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args()

    path = Path(args.vipdoc) / "sh" / "lday" / f"sh{CODE}.day"
    vip = parse_day(path) if path.is_file() else []
    print(f"vipdoc {len(vip)} 根  {vip[0]['date']}..{vip[-1]['date']}  末收 {vip[-1]['close']:.2f}" if vip else f"vipdoc 不存在（{path}），自动改用纯 eltdx 800 根")

    tail: list[dict[str, Any]] = []
    try:
        tail = fetch_eltdx()
        if tail:
            print(f"eltdx  {len(tail)} 根  {tail[0]['date']}..{tail[-1]['date']}  末收 {tail[-1]['close']:.2f}")
    except Exception as exc:  # noqa: BLE001
        print(f"eltdx 拉取失败：{type(exc).__name__}: {exc}（回退已有 vipdoc）")

    got = merge(vip, tail)
    series = drop_live_bar(got["series"])
    if not series:
        raise SystemExit("vipdoc 与 eltdx 均未取到 880008 日线，无法落盘")
    print(f"合并   {len(series)} 根  {series[0]['date']}..{series[-1]['date']}  重叠 {got['overlap_n']} 日 收盘最大差 {got['overlap_max_diff']}")
    print(f"尾部来源分布：eltdx {sum(1 for r in series if r['source'] == 'eltdx')} / vipdoc {sum(1 for r in series if r['source'] == 'vipdoc')}")
    if args.dry_run:
        print("dry-run：不写文件")
        return 0

    doc = {
        "meta": {
            "source": "vipdoc sh880008.day（历史）+ eltdx bars.get('sh880008')（尾部）" if vip else "eltdx bars.get('sh880008', 800)（独立部署无 vipdoc 模式）",
            "caliber": "880008 = 全A指数（与 880005 同日 amount 一致，同源）；价格×100 存于 vipdoc，已 ÷100；eltdx 点位直接用",
            "vipdoc_last": vip[-1]["date"] if vip else None, "eltdx_last": tail[-1]["date"] if tail else None,
            "merged_last": series[-1]["date"], "rows": len(series), "overlap_n": got["overlap_n"],
            "overlap_max_diff": got["overlap_max_diff"], "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
        "series": series,
    }
    primary = Path(args.data_dir).expanduser().resolve() / "panel_v2" / "thermometer" / "index_880008_series.json" if args.data_dir else SERIES_FILE
    payload = json.dumps(doc, ensure_ascii=False)
    for tgt in dict.fromkeys([primary] + ([Path(args.out).expanduser().resolve()] if args.out else [])):
        tgt.parent.mkdir(parents=True, exist_ok=True)
        tmp = tgt.with_suffix(".json.tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, tgt)
        print(f"已写 {tgt}（{len(series)} 根，最新 {doc['meta']['merged_last']}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
