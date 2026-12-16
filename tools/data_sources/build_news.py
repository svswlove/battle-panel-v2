# -*- coding: utf-8 -*-
"""tools/data_sources/build_news.py · 独立便携版快讯库采集器与零侵入子进程垫片（纯 stdlib）。"""
from __future__ import annotations

import argparse, datetime as dt, hashlib, json, re, ssl, time, urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from . import _util as _u
except ImportError:
    import _util as _u

ROOT, TZ_SH = _u.ROOT, _u.TZ_SH
WS_DEFAULT, DATA_DIR_DEFAULT = _u.default_ws(), _u.default_data_dir()
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36"
SCHEMA_SQL = [
    "CREATE TABLE IF NOT EXISTS news_raw (uid TEXT PRIMARY KEY, source TEXT NOT NULL, source_id TEXT NOT NULL, source_ts INTEGER, trade_date TEXT NOT NULL DEFAULT '', time_text TEXT NOT NULL DEFAULT '', fetched_at TEXT NOT NULL, parse_warn INTEGER NOT NULL DEFAULT 0, title TEXT NOT NULL DEFAULT '', content TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', source_level TEXT NOT NULL DEFAULT '', source_sort TEXT NOT NULL DEFAULT '', stocks_json TEXT NOT NULL DEFAULT '[]', stock_codes TEXT NOT NULL DEFAULT '', stock_names TEXT NOT NULL DEFAULT '', raw_json TEXT NOT NULL DEFAULT '{}', first_run_id TEXT)",
    "CREATE TABLE IF NOT EXISTS news_tag (uid TEXT PRIMARY KEY, norm_title TEXT, usability TEXT, usability_reason TEXT, flags TEXT, rule_version TEXT, tagged_at TEXT)",
    "CREATE TABLE IF NOT EXISTS news_group (group_id INTEGER PRIMARY KEY AUTOINCREMENT, group_key TEXT UNIQUE NOT NULL, norm_title TEXT, first_uid TEXT, first_source_ts INTEGER, member_count INTEGER DEFAULT 0, created_at TEXT)",
    "CREATE TABLE IF NOT EXISTS news_group_member (uid TEXT PRIMARY KEY, group_id INTEGER NOT NULL, added_at TEXT)",
    "CREATE TABLE IF NOT EXISTS source_state (source TEXT PRIMARY KEY, cursor TEXT, cursor_ts INTEGER, status TEXT, status_reason TEXT, consecutive_failures INTEGER DEFAULT 0, last_success_at TEXT, last_nonempty_at TEXT, last_error_at TEXT, last_error TEXT, last_run_id TEXT, updated_at TEXT)",
    "CREATE TABLE IF NOT EXISTS run_log (run_id TEXT NOT NULL, source TEXT NOT NULL, started_at TEXT, finished_at TEXT, mode TEXT, status TEXT, pages INTEGER DEFAULT 0, fetched INTEGER DEFAULT 0, inserted INTEGER DEFAULT 0, dup INTEGER DEFAULT 0, requests INTEGER DEFAULT 0, min_interval_s REAL, oldest_ts INTEGER, newest_ts INTEGER, error TEXT, note TEXT, PRIMARY KEY (run_id, source))",
]
_U1_KW = ("国务院", "央行", "证监会", "发改委", "财政部", "工信部", "政治局", "降准", "降息", "关税", "美联储", "中标", "业绩预增", "回购", "并购", "重组", "涨价", "量产")
_U2_KW = ("半导体", "芯片", "算力", "AI", "人工智能", "机器人", "新能源", "固态电池", "光伏", "医药", "创新药", "军工", "低空", "商业航天", "涨停", "突破", "发布", "合作", "订单")
_CODE6_RE = re.compile(r"(?<!\d)((?:00|30|60|68)\d{4})(?!\d)")
_SHIM_CODE = (
    "# -*- coding: utf-8 -*-\nfrom __future__ import annotations\nimport os, subprocess, sys\nfrom pathlib import Path\n"
    "def _find(ws):\n"
    "    cs = [ws/'app/tools/data_sources/build_news.py', ws/'tools/data_sources/build_news.py'] + [Path(r.strip())/'tools/data_sources/build_news.py' for r in os.environ.get('PYTHONPATH','').split(os.pathsep) if r.strip()]\n"
    "    return next((c for c in cs if c.is_file()), cs[0])\n"
    "def main():\n"
    "    ws = Path(os.environ.get('PANEL_V2_WS') or Path(__file__).resolve().parents[2])\n"
    "    dd = Path(os.environ.get('PANEL_V2_DATA_DIR') or (ws/'data'))\n"
    "    return subprocess.run([sys.executable, '-X', 'utf8', str(_find(ws)), '--ws', str(ws), '--data-dir', str(dd)]).returncode\n"
    "if __name__ == '__main__': raise SystemExit(main())\n"
)

def _norm_title(s: str) -> str:
    return re.sub(r"[\s【】\[\]（）()，。！？、：；,.!?:;\"'“”‘’]+", "", str(s or ""))[:40]
def _classify_usability(title: str, content: str, level: str, has_stocks: bool) -> Tuple[str, str]:
    txt = f"{title or ''} {content or ''}"
    if str(level).upper() == "A" or any(k in txt for k in _U1_KW):
        return "U1", "policy_or_major"
    return ("U2", "sector_or_stock") if (has_stocks or any(k in txt for k in _U2_KW)) else ("U3", "general")
def _http_json(url: str, referer: str, timeout: float = 10.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Referer": referer})
    with urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context()) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))
def _fetch_cls_telegraph(limit: int = 50) -> List[Dict[str, Any]]:
    doc = _http_json(f"https://www.cls.cn/nodeapi/updateTelegraphList?app=CailianpressWeb&os=web&rn={limit}&sv=8.4.6", "https://www.cls.cn/telegraph")
    return [
        {"source": "cls", "source_id": sid, "source_ts": int(it.get("ctime") or 0) or int(time.time()),
         "title": title, "content": content, "url": f"https://www.cls.cn/detail/{sid}",
         "source_level": str(it.get("level") or "").strip().upper(),
         "stocks_list": it.get("stock_list") if isinstance(it.get("stock_list"), list) else []}
        for it in (((doc or {}).get("data") or {}).get("roll_data") or [])
        if isinstance(it, dict) and (sid := str(it.get("id") or ""))
        and ((title := str(it.get("title") or "").strip()) or (content := str(it.get("content") or it.get("brief") or "").strip()))
        and (content := str(it.get("content") or it.get("brief") or "").strip()) is not None
    ]

def _fetch_em_kuaixun(limit: int = 50) -> List[Dict[str, Any]]:
    doc = _http_json(f"https://np-listapi.eastmoney.com/comm/web/getFastNewsList?client=web&biz=web_724&fastColumn=102&sortEnd=&pageSize={limit}&req_trace={int(time.time() * 1000)}", "https://kuaixun.eastmoney.com/")
    out = []
    for it in (((doc or {}).get("data") or {}).get("fastNewsList") or []):
        if not isinstance(it, dict) or not (sid := str(it.get("code") or "")):
            continue
        title, content, ts = str(it.get("title") or "").strip(), str(it.get("summary") or it.get("title") or "").strip(), int(time.time())
        try:
            if show_t := str(it.get("showTime") or "").strip():
                ts = int(dt.datetime.strptime(show_t[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ_SH).timestamp())
        except ValueError:
            pass
        if title or content:
            out.append({"source": "em", "source_id": sid, "source_ts": ts, "title": title, "content": content,
                        "url": f"https://finance.eastmoney.com/a/{sid}.html", "source_level": "B",
                        "stocks_list": it.get("stockList") if isinstance(it.get("stockList"), list) else []})
    return out
def _extract_stocks(item: Dict[str, Any], names_map: Dict[str, str]) -> Tuple[List[Dict[str, str]], str, str]:
    found: Dict[str, str] = {}
    for st in item.get("stocks_list") or []:
        raw_c = str(st.get("StockID") or st.get("code") or st.get("stock_id") or "") if isinstance(st, dict) else (st if isinstance(st, str) else "")
        if m := _CODE6_RE.search(raw_c):
            c6 = m.group(1)
            found[c6] = str((st.get("name") or st.get("stock_name") if isinstance(st, dict) else None) or names_map.get(c6) or c6)
    for m in _CODE6_RE.finditer(f"{item.get('title') or ''} {item.get('content') or ''}"):
        if (c6 := m.group(1)) in names_map and c6 not in found:
            found[c6] = names_map[c6]
    slist = [{"code": c, "name": n} for c, n in list(found.items())[:10]]
    return slist, " ".join(x["code"] for x in slist), " ".join(x["name"] for x in slist)
def install_news_ingest_shim(ws_dir: Path, log=print) -> None:
    ws = Path(ws_dir).expanduser().resolve()
    if (ws / "projects" / "panel-v2").is_dir():
        return
    proj = ws / "projects" / "news-events"
    runner, main_p = proj / "run_ingest.py", proj / "news_events" / "__main__.py"
    if runner.is_file() and main_p.is_file() and "PYTHONPATH" in runner.read_text(encoding="utf-8", errors="ignore"):
        return
    (proj / "news_events").mkdir(parents=True, exist_ok=True)
    runner.write_text(_SHIM_CODE, encoding="utf-8")
    (proj / "news_events" / "__init__.py").write_text("# standalone news_events shim\n", encoding="utf-8")
    main_p.write_text("from pathlib import Path\nimport runpy\nrunpy.run_path(str(Path(__file__).resolve().parents[1]/'run_ingest.py'), run_name='__main__')\n", encoding="utf-8")
    log(f"[news] 已安装便携版快讯拉取垫片：{proj}")
def ensure_event_ledger_dir(ws_dir: Path) -> None:
    (Path(ws_dir) / "夏天-activity" / "事件台账").mkdir(parents=True, exist_ok=True)
def build_news_db(ws_dir: Path, data_dir: Path, panel_dir: Optional[Path] = None, *, offline: bool = False, install_shim: bool = False, dry_run: bool = False, log=print) -> Dict[str, Any]:
    t0 = time.time()
    ws, ddir = Path(ws_dir).expanduser().resolve(), Path(data_dir).expanduser().resolve()
    pdir, now = _u.resolve_path(str(panel_dir) if panel_dir else None, ddir / "panel"), _u.now_sh()
    asof, run_id = now.strftime("%Y-%m-%d %H:%M:%S"), "standalone_" + now.strftime("%Y%m%d_%H%M%S")
    doc_sn = _u.read_json_safe(ddir / "stock_names.json") or {}
    names_map = {str(k).zfill(6): str(v) for k, v in (doc_sn.get("names") or {}).items()} if isinstance(doc_sn.get("names"), dict) else {}

    items, source_results = [], {}
    if not offline:
        for src_name, fn in (("cls", _fetch_cls_telegraph), ("em", _fetch_em_kuaixun)):
            try:
                got = fn(50)
                items.extend(got)
                source_results[src_name] = ("ok", len(got), "")
            except Exception as exc:  # noqa: BLE001
                source_results[src_name] = ("error", 0, f"{type(exc).__name__}: {exc}")
    if not items:
        items.append({"source": "cls", "source_id": f"local_{now.strftime('%Y%m%d')}", "source_ts": int(now.timestamp()),
                      "title": f"【本地快讯初始化】{now.strftime('%Y-%m-%d')} 快讯库已就绪",
                      "content": "当前网络未拉到外部快讯流或处于离线模式；联网后点击页面「重试拉取」即可实时同步财联社/东方财富 7×24 电报。",
                      "url": "", "source_level": "B", "stocks_list": []})
        source_results.setdefault("cls", ("ok", 1, "local_fallback"))
    if dry_run:
        return {"ok": True, "fetched": len(items), "inserted": 0}

    news_db = ddir / "news" / "news.db"
    con, inserted = _u.open_db(news_db, wal=True, ddl=SCHEMA_SQL), 0
    try:
        for it in items:
            uid, ts = f"{it['source']}:{it['source_id']}", int(it["source_ts"])
            dt_obj = dt.datetime.fromtimestamp(ts, TZ_SH)
            d8, hm = dt_obj.strftime("%Y%m%d"), dt_obj.strftime("%H:%M")
            slist, codes_s, names_s = _extract_stocks(it, names_map)
            u_code, u_reason = _classify_usability(it["title"], it["content"], it["source_level"], bool(slist))
            nt = _norm_title(it["title"] or it["content"][:30])
            cur = con.execute("INSERT OR IGNORE INTO news_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              (uid, it["source"], str(it["source_id"]), ts, d8, hm, asof, 0, it["title"], it["content"], it["url"], it["source_level"], str(ts), json.dumps(slist, ensure_ascii=False), codes_s, names_s, "{}", run_id))
            inserted += int(cur.rowcount > 0)
            con.execute("INSERT OR REPLACE INTO news_tag VALUES (?,?,?,?,?,?,?)", (uid, nt, u_code, u_reason, "[]", "standalone_v1", asof))
            gkey = hashlib.md5(f"{d8}:{nt or uid}".encode("utf-8")).hexdigest()[:16]
            con.execute("INSERT OR IGNORE INTO news_group (group_key,norm_title,first_uid,first_source_ts,member_count,created_at) VALUES (?,?,?,?,1,?)", (gkey, nt, uid, ts, asof))
            if gid := con.execute("SELECT group_id FROM news_group WHERE group_key=?", (gkey,)).fetchone():
                con.execute("INSERT OR IGNORE INTO news_group_member VALUES (?,?,?)", (uid, gid[0], asof))
        con.execute("UPDATE news_group SET member_count = (SELECT COUNT(*) FROM news_group_member m WHERE m.group_id = news_group.group_id)")
        now_ts = int(now.timestamp())
        for src_name, (st, cnt, err) in source_results.items():
            con.execute(
                "INSERT INTO source_state VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET cursor_ts=excluded.cursor_ts, status=excluded.status, status_reason=excluded.status_reason, consecutive_failures=CASE WHEN excluded.status='ok' THEN 0 ELSE source_state.consecutive_failures+1 END, last_success_at=COALESCE(excluded.last_success_at,source_state.last_success_at), last_nonempty_at=COALESCE(excluded.last_nonempty_at,source_state.last_nonempty_at), last_error_at=COALESCE(excluded.last_error_at,source_state.last_error_at), last_error=excluded.last_error, last_run_id=excluded.last_run_id, updated_at=excluded.updated_at",
                (src_name, str(now_ts), now_ts, st, "standalone" if st == "ok" else err[:120], 0 if st == "ok" else 1, asof if st == "ok" else None, asof if cnt > 0 else None, asof if st != "ok" else None, err[:200] or None, run_id, asof),
            )
            con.execute("INSERT OR REPLACE INTO run_log (run_id,source,started_at,finished_at,mode,status,pages,fetched,inserted,dup,requests,error,note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (run_id, src_name, asof, asof, "standalone", st, 1, cnt, inserted, max(0, cnt - inserted), 1, err[:200] or None, "build_news.py"))
        con.commit()
    finally:
        con.close()

    focus_path = pdir / "focus_levels.json"
    if not focus_path.is_file():
        wl = _u.read_json_safe(pdir / "watchlist.json") or {}
        focus_items = [{"code": str(it["code"]), "name": str(it.get("name") or it["code"]), "source": "watchlist"}
                       for it in (wl.get("items") or []) if isinstance(it, dict) and it.get("code")]
        _u.write_json_atomic(focus_path, {"meta": {"schema_version": "1.0.0", "document_type": "focus_levels", "generated_at": asof, "producer": "tools/data_sources/build_news.py"}, "date": now.strftime("%Y-%m-%d"), "items": focus_items})
    ensure_event_ledger_dir(ws)
    if install_shim:
        install_news_ingest_shim(ws, log=log)
    log(f"[news] 完成（{time.time() - t0:.1f}s）：抓取 {len(items)} 条，新入库 {inserted} 条 -> {news_db}")
    return {"ok": True, "fetched": len(items), "inserted": inserted}
def main(argv: Optional[Sequence[str]] = None) -> int:
    _u.utf8_stdout()
    ap = argparse.ArgumentParser(description="独立便携版快讯库采集器")
    ap.add_argument("--ws", default=str(WS_DEFAULT))
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT))
    ap.add_argument("--panel-dir", default=None)
    for opt in ("--offline", "--install-shim", "--dry-run"):
        ap.add_argument(opt, action="store_true")
    args = ap.parse_args(argv)
    ws, ddir = Path(args.ws).expanduser().resolve(), Path(args.data_dir).expanduser().resolve()
    build_news_db(ws, ddir, _u.resolve_path(args.panel_dir, ddir / "panel"), offline=args.offline, install_shim=args.install_shim, dry_run=args.dry_run)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
