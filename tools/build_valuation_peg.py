# -*- coding: utf-8 -*-
"""tools/build_valuation_peg.py · 独立便携版 PEG 与行业估值雷达静态页生成器（纯标准库）。

数据源：
  1. 本地只读：`{data_dir}/panel_v2/score/latest.json`、`{data_dir}/stock_names.json`、
     `{data_dir}/ths_board.db`、`{data_dir}/panel/amv_mainline_v3_latest.json`。
  2. 可选公网增强（失败自动降级）：批量请求腾讯公开行情 `https://qt.gtimg.cn/q=...`
     拉取核心标的实时 PE-TTM、PB、总市值、涨跌幅。

输出：`{ws}/夏天-activity/工具/peg/output/peg_dashboard.html`（由 `valuation` 插件只读托管）。
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import sqlite3
import ssl
import sys
import time
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
WS_DEFAULT = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else ROOT.parent.parent
DATA_DIR_DEFAULT = Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_DATA_DIR") else (WS_DEFAULT / "data")
TZ_SH = dt.timezone(dt.timedelta(hours=8))


def _read_json_opt(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _to_qt_code(code6: str) -> str:
    c = str(code6).strip().zfill(6)
    if c.startswith(("6", "9")):
        return "sh" + c
    if c.startswith(("4", "8", "92")):
        return "bj" + c
    return "sz" + c


def _fetch_tencent_valuation(codes6: Sequence[str], timeout: float = 8.0) -> Dict[str, Dict[str, Optional[float]]]:
    """批量拉取腾讯公开行情中的 PE-TTM (idx 39)、PB (idx 46)、总市值亿 (idx 45)、涨跌幅 (idx 32)。"""
    out: Dict[str, Dict[str, Optional[float]]] = {}
    ctx = ssl._create_unverified_context()
    headers = {"User-Agent": "Mozilla/5.0"}
    unique = list(dict.fromkeys(str(c).zfill(6) for c in codes6 if len(str(c).strip()) == 6))
    for i in range(0, len(unique), 60):
        batch = unique[i:i + 60]
        q_str = ",".join(_to_qt_code(c) for c in batch)
        url = f"https://qt.gtimg.cn/q={q_str}"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                text = resp.read().decode("gbk", errors="ignore")
        except Exception:  # noqa: BLE001
            continue
        for line in text.splitlines():
            if '="' not in line:
                continue
            parts = line.split('="', 1)[1].rstrip('";').split("~")
            if len(parts) < 47:
                continue
            c6 = str(parts[2]).strip().zfill(6)

            def _f(idx: int) -> Optional[float]:
                try:
                    v = float(parts[idx])
                    return v if (v == v and abs(v) < 1e9) else None
                except (ValueError, IndexError):
                    return None

            out[c6] = {
                "price": _f(3),
                "pct": _f(32),
                "pe": _f(39),
                "mcap_yi": _f(45),
                "pb": _f(46),
                "name": str(parts[1]).strip() or None,
            }
    return out


def build_valuation_html(
    ws_dir: Path,
    data_dir: Path,
    *,
    out_path: Optional[Path] = None,
    offline: bool = False,
    dry_run: bool = False,
    log=print,
) -> Path:
    t0 = time.time()
    ws = Path(ws_dir).expanduser().resolve()
    ddir = Path(data_dir).expanduser().resolve()
    target = Path(out_path).expanduser().resolve() if out_path else (ws / "夏天-activity" / "工具" / "peg" / "output" / "peg_dashboard.html")

    score_doc = _read_json_opt(ddir / "panel_v2" / "score" / "latest.json")
    names_raw = _read_json_opt(ddir / "stock_names.json")
    names_map = names_raw.get("names") if isinstance(names_raw.get("names"), dict) else {}
    ml_doc = _read_json_opt(ddir / "panel" / "amv_mainline_v3_latest.json")

    rows_raw = [r for r in (score_doc.get("rows") or []) if isinstance(r, dict)]
    asof = str((score_doc.get("meta") or {}).get("asof") or dt.datetime.now(TZ_SH).strftime("%Y-%m-%d"))

    # 按综合分 + 估值分选出代表性核心标的池（Top 120）
    rows_sorted = sorted(rows_raw, key=lambda r: float(r.get("score") or 0.0), reverse=True)
    top_rows = rows_sorted[:120]
    codes = [str(r.get("code6") or r.get("code") or "").split(".")[0].zfill(6) for r in top_rows]

    qt_map: Dict[str, Dict[str, Optional[float]]] = {}
    if not offline and codes:
        qt_map = _fetch_tencent_valuation(codes)

    # 行业估值聚合（按二级行业）
    sec_bucket: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    table_rows: List[Dict[str, Any]] = []
    for r in top_rows:
        c6 = str(r.get("code6") or r.get("code") or "").split(".")[0].zfill(6)
        q = qt_map.get(c6) or {}
        nm = str(names_map.get(c6) or q.get("name") or r.get("name") or c6)
        sec = str(r.get("sector_name") or "未分类")
        pe = q.get("pe")
        pb = q.get("pb")
        mcap = q.get("mcap_yi")
        pct = q.get("pct")
        sc = float(r.get("score") or 0.0)
        val_sc = r.get("dim_value")
        grade = str(r.get("grade") or "—")
        item = {
            "code6": c6, "name": nm, "sector": sec, "score": sc, "grade": grade,
            "val_sc": val_sc, "pe": pe, "pb": pb, "mcap": mcap, "pct": pct,
        }
        table_rows.append(item)
        sec_bucket[sec].append(item)

    # 行业均值摘要（取前 12 个行业）
    sec_summary: List[Tuple[str, int, Optional[float], Optional[float], float]] = []
    for sec, items in sec_bucket.items():
        pes = [x["pe"] for x in items if x["pe"] is not None and 0 < x["pe"] < 300]
        pbs = [x["pb"] for x in items if x["pb"] is not None and 0 < x["pb"] < 50]
        avg_pe = round(sum(pes) / len(pes), 1) if pes else None
        avg_pb = round(sum(pbs) / len(pbs), 2) if pbs else None
        avg_sc = round(sum(x["score"] for x in items) / len(items), 1)
        sec_summary.append((sec, len(items), avg_pe, avg_pb, avg_sc))
    sec_summary.sort(key=lambda x: (-x[1], -x[4]))

    now_s = dt.datetime.now(TZ_SH).strftime("%Y-%m-%d %H:%M:%S")
    pe_valid = [x["pe"] for x in table_rows if x["pe"] is not None and 0 < x["pe"] < 300]
    med_pe = round(sorted(pe_valid)[len(pe_valid) // 2], 1) if pe_valid else None
    pb_valid = [x["pb"] for x in table_rows if x["pb"] is not None and 0 < x["pb"] < 50]
    med_pb = round(sorted(pb_valid)[len(pb_valid) // 2], 2) if pb_valid else None

    def _fmt(v: Any, d: int = 1, sfx: str = "") -> str:
        if v is None:
            return "—"
        try:
            return f"{float(v):.{d}f}{sfx}"
        except (TypeError, ValueError):
            return "—"

    sec_cards_html = "\n".join(
        f"<div class='scard'><div class='stitle'>{html.escape(s)}</div>"
        f"<div class='smeta'>样本 {n} 只 · 均分 <b>{sc:.1f}</b></div>"
        f"<div class='svals'>PE <b>{_fmt(pe, 1)}</b> · PB <b>{_fmt(pb, 2)}</b></div></div>"
        for s, n, pe, pb, sc in sec_summary[:12]
    ) or "<div class='mut'>暂无行业估值样本（请先运行一次完整数据更新）</div>"

    tr_list: List[str] = []
    for idx, x in enumerate(table_rows, 1):
        pct_cls = "up" if (x["pct"] or 0) > 0 else ("down" if (x["pct"] or 0) < 0 else "")
        pct_txt = f"{x['pct']:+.2f}%" if x["pct"] is not None else "—"
        tr_list.append(
            f"<tr data-sec='{html.escape(x['sector'])}' data-q='{html.escape((x['code6'] + ' ' + x['name'] + ' ' + x['sector']).lower())}'>"
            f"<td class='num'>{idx}</td>"
            f"<td><b>{html.escape(x['name'])}</b> <span class='code'>{html.escape(x['code6'])}</span></td>"
            f"<td>{html.escape(x['sector'])}</td>"
            f"<td class='num'><span class='g'>{html.escape(x['grade'])}</span> {x['score']:.1f}</td>"
            f"<td class='num'>{_fmt(x['val_sc'], 1)}</td>"
            f"<td class='num'>{_fmt(x['pe'], 1)}</td>"
            f"<td class='num'>{_fmt(x['pb'], 2)}</td>"
            f"<td class='num'>{_fmt(x['mcap'], 1)}</td>"
            f"<td class='num {pct_cls}'>{pct_txt}</td>"
            f"</tr>"
        )
    rows_html = "\n".join(tr_list) or "<tr><td colspan='9' class='mut'>暂无估值数据</td></tr>"

    page = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PEG 与核心标的估值雷达 · {html.escape(asof)}</title>
<style>
:root {{
  --bg:#0f141b; --card:#161d27; --card2:#1c2532; --fg:#e6edf6; --dim:#8b9bb0;
  --line:#273345; --accent:#4ea1ff; --up:#ef5350; --down:#26a69a; --warn:#f5b041;
}}
@media (prefers-color-scheme: light) {{
  :root {{ --bg:#f5f7fa; --card:#ffffff; --card2:#f0f3f8; --fg:#1d2733; --dim:#5c6b7c; --line:#dce3ec; --accent:#2563eb; }}
}}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:18px 22px 32px; background:var(--bg); color:var(--fg); font:13px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; }}
.hd {{ display:flex; flex-wrap:wrap; align-items:center; gap:12px; margin-bottom:16px; }}
.hd h1 {{ margin:0; font-size:18px; font-weight:700; }}
.pill {{ padding:3px 10px; border-radius:999px; background:var(--card2); border:1px solid var(--line); color:var(--dim); font-size:12px; }}
.kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:10px; margin-bottom:16px; }}
.kpi {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:12px 14px; }}
.kpi .lbl {{ color:var(--dim); font-size:12px; }}
.kpi .val {{ font-size:20px; font-weight:700; margin-top:4px; }}
.sec-grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(180px,1fr)); gap:10px; margin-bottom:18px; }}
.scard {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:10px 12px; }}
.stitle {{ font-weight:600; font-size:13px; margin-bottom:3px; }}
.smeta,.svals {{ font-size:12px; color:var(--dim); }}
.svals b,.smeta b {{ color:var(--fg); }}
.bar {{ display:flex; align-items:center; gap:10px; margin-bottom:10px; }}
.bar input {{ background:var(--card); color:var(--fg); border:1px solid var(--line); border-radius:8px; padding:6px 10px; width:260px; outline:none; }}
.bar input:focus {{ border-color:var(--accent); }}
.tbl-wrap {{ background:var(--card); border:1px solid var(--line); border-radius:10px; overflow:auto; max-height:62vh; }}
table {{ width:100%; border-collapse:collapse; }}
th,td {{ padding:8px 10px; border-bottom:1px solid var(--line); text-align:left; white-space:nowrap; }}
th {{ position:sticky; top:0; background:var(--card2); color:var(--dim); font-weight:600; font-size:12px; }}
tr:hover td {{ background:var(--card2); }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
.code {{ color:var(--dim); font-size:11px; margin-left:4px; }}
.g {{ display:inline-block; padding:1px 6px; border-radius:4px; background:var(--card2); border:1px solid var(--line); font-size:11px; margin-right:4px; }}
.up {{ color:var(--up); }} .down {{ color:var(--down); }} .mut {{ color:var(--dim); padding:16px; text-align:center; }}
.foot {{ margin-top:14px; font-size:12px; color:var(--dim); }}
</style>
</head>
<body>
  <div class="hd">
    <h1>PEG 与核心标的估值雷达</h1>
    <span class="pill">数据日：{html.escape(asof)}</span>
    <span class="pill">生成：{html.escape(now_s)}</span>
    <span class="pill">口径：开源独立版（六维打分 Top120 + 腾讯实时 PE/PB）</span>
  </div>
  <div class="kpis">
    <div class="kpi"><div class="lbl">核心跟踪池</div><div class="val">{len(table_rows)} 只</div></div>
    <div class="kpi"><div class="lbl">覆盖 PE-TTM 有效</div><div class="val">{len(pe_valid)} 只</div></div>
    <div class="kpi"><div class="lbl">池内 PE 中位数</div><div class="val">{_fmt(med_pe, 1)}x</div></div>
    <div class="kpi"><div class="lbl">池内 PB 中位数</div><div class="val">{_fmt(med_pb, 2)}x</div></div>
  </div>
  <div class="sec-grid">{sec_cards_html}</div>
  <div class="bar">
    <input id="q" type="text" placeholder="搜索代码 / 股票名 / 行业…" oninput="filterRows()">
    <span id="cnt" class="pill">显示 {len(table_rows)} / {len(table_rows)}</span>
  </div>
  <div class="tbl-wrap">
    <table>
      <thead><tr>
        <th class="num">#</th><th>标的</th><th>二级行业</th><th class="num">综合打分</th>
        <th class="num">估值分位</th><th class="num">PE-TTM</th><th class="num">PB</th>
        <th class="num">总市值(亿)</th><th class="num">涨跌幅</th>
      </tr></thead>
      <tbody id="tb">{rows_html}</tbody>
    </table>
  </div>
  <div class="foot">提示：本页由 <code>tools/build_valuation_peg.py</code> 本地生成，点击顶栏「刷新数据」可随时重算更新；亦可用任意自有估值 HTML 替换 <code>夏天-activity/工具/peg/output/peg_dashboard.html</code>。</div>
<script>
function filterRows(){{
  var q=(document.getElementById('q').value||'').trim().toLowerCase();
  var trs=document.querySelectorAll('#tb tr[data-q]');
  var shown=0;
  for(var i=0;i<trs.length;i++){{
    var ok=!q||trs[i].getAttribute('data-q').indexOf(q)>=0;
    trs[i].style.display=ok?'':'none';
    if(ok) shown++;
  }}
  document.getElementById('cnt').textContent='显示 '+shown+' / '+trs.length;
}}
</script>
</body>
</html>
"""
    if not dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".html.tmp")
        tmp.write_text(page, encoding="utf-8")
        os.replace(tmp, target)
    log(f"[valuation] 已写 {target}（{len(table_rows)} 只标的，有效 PE {len(pe_valid)} 只，耗时 {time.time() - t0:.1f}s）")
    return target


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="独立便携版 PEG 估值雷达静态页生成器")
    ap.add_argument("--ws", default=str(WS_DEFAULT), help="工作区根目录")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT), help="数据目录")
    ap.add_argument("--out", default=None, help="输出 HTML 路径")
    ap.add_argument("--offline", action="store_true", help="不连公网，仅用本地打分数据")
    ap.add_argument("--dry-run", action="store_true", help="只算不落盘")
    args = ap.parse_args(argv)

    build_valuation_html(
        Path(args.ws), Path(args.data_dir),
        out_path=Path(args.out) if args.out else None,
        offline=args.offline, dry_run=args.dry_run,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
