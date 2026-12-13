# -*- coding: utf-8 -*-
"""tools/data_sources/build_news.py · 独立便携版快讯库采集器与零侵入子进程垫片（纯标准库）。

职责：
  1. 初始化 `{data_dir}/news/news.db` 的完整 6 表结构（与 `app/plugins/news` 只读查询完全同构，
     零改动 `app/plugins/news/` 与 `app/core/`）。
  2. 拉取公开 7×24 财经快讯（财联社电报 / 东方财富快讯公开流，带超时与离线盘面摘要兜底），
     基于 `{data_dir}/stock_names.json` 关联个股代码，按公开关键词规则打标 U1–U5。
  3. 确保 `{panel_dir}/focus_levels.json` 与 `{ws}/夏天-activity/事件台账/` 存在，使快讯页
     「跟我有关」焦点池与「切到事件时间轴」按钮均正常可用。
  4. 传入 `--install-shim` 且 `{ws}` 为独立便携目录（非 `OH-WorkSpace` 生产仓）时，自动在
     `{ws}/projects/news-events/` 放置轻量化垫片，使快讯页「重试拉取」按钮原生跑通。
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import ssl
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
WS_DEFAULT = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else ROOT.parent.parent
DATA_DIR_DEFAULT = Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_DATA_DIR") else (WS_DEFAULT / "data")
TZ_SH = dt.timezone(dt.timedelta(hours=8))

SCHEMA_SQL = [
    """CREATE TABLE IF NOT EXISTS news_raw (
         uid TEXT PRIMARY KEY, source TEXT NOT NULL, source_id TEXT NOT NULL,
         source_ts INTEGER, trade_date TEXT NOT NULL DEFAULT '', time_text TEXT NOT NULL DEFAULT '',
         fetched_at TEXT NOT NULL, parse_warn INTEGER NOT NULL DEFAULT 0,
         title TEXT NOT NULL DEFAULT '', content TEXT NOT NULL DEFAULT '',
         url TEXT NOT NULL DEFAULT '', source_level TEXT NOT NULL DEFAULT '',
         source_sort TEXT NOT NULL DEFAULT '', stocks_json TEXT NOT NULL DEFAULT '[]',
         stock_codes TEXT NOT NULL DEFAULT '', stock_names TEXT NOT NULL DEFAULT '',
         raw_json TEXT NOT NULL DEFAULT '{}', first_run_id TEXT)""",
    """CREATE TABLE IF NOT EXISTS news_tag (
         uid TEXT PRIMARY KEY, norm_title TEXT, usability TEXT,
         usability_reason TEXT, flags TEXT, rule_version TEXT, tagged_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS news_group (
         group_id INTEGER PRIMARY KEY AUTOINCREMENT, group_key TEXT UNIQUE NOT NULL,
         norm_title TEXT, first_uid TEXT, first_source_ts INTEGER,
         member_count INTEGER DEFAULT 0, created_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS news_group_member (
         uid TEXT PRIMARY KEY, group_id INTEGER NOT NULL, added_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS source_state (
         source TEXT PRIMARY KEY, cursor TEXT, cursor_ts INTEGER, status TEXT,
         status_reason TEXT, consecutive_failures INTEGER DEFAULT 0,
         last_success_at TEXT, last_nonempty_at TEXT, last_error_at TEXT,
         last_error TEXT, last_run_id TEXT, updated_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS run_log (
         run_id TEXT NOT NULL, source TEXT NOT NULL, started_at TEXT, finished_at TEXT,
         mode TEXT, status TEXT, pages INTEGER DEFAULT 0, fetched INTEGER DEFAULT 0,
         inserted INTEGER DEFAULT 0, dup INTEGER DEFAULT 0, requests INTEGER DEFAULT 0,
         min_interval_s REAL, oldest_ts INTEGER, newest_ts INTEGER, error TEXT, note TEXT,
         PRIMARY KEY (run_id, source))""",
]

_U1_KW = ("国务院", "央行", "证监会", "发改委", "财政部", "工信部", "政治局", "降准", "降息", "关税", "美联储", "中标", "业绩预增", "回购", "并购", "重组", "涨价", "量产")
_U2_KW = ("半导体", "芯片", "算力", "AI", "人工智能", "机器人", "新能源", "固态电池", "光伏", "医药", "创新药", "军工", "低空", "商业航天", "涨停", "突破", "发布", "合作", "订单")
_CODE6_RE = re.compile(r"(?<!\d)((?:00|30|60|68)\d{4})(?!\d)")


def _now_sh() -> dt.datetime:
    return dt.datetime.now(TZ_SH)


def _norm_title(s: str) -> str:
    return re.sub(r"[\s【】\[\]（）()，。！？、：；,.!?:;\"'“”‘’]+", "", str(s or ""))[:40]


def _classify_usability(title: str, content: str, level: str, has_stocks: bool) -> Tuple[str, str]:
    txt = (title or "") + " " + (content or "")
    if str(level).upper() == "A" or any(k in txt for k in _U1_KW):
        return "U1", "policy_or_major"
    if has_stocks or any(k in txt for k in _U2_KW):
        return "U2", "sector_or_stock"
    return "U3", "general"


def _http_json(url: str, headers: Dict[str, str], timeout: float = 10.0) -> Any:
    ctx = ssl._create_unverified_context()
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _fetch_cls_telegraph(limit: int = 50) -> List[Dict[str, Any]]:
    """拉取财联社公开电报流（无需登录，失败返回空列表）。"""
    url = f"https://www.cls.cn/nodeapi/updateTelegraphList?app=CailianpressWeb&os=web&rn={limit}&sv=8.4.6"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
        "Referer": "https://www.cls.cn/telegraph",
    }
    doc = _http_json(url, headers, timeout=10.0)
    rows = (((doc or {}).get("data") or {}).get("roll_data") or [])
    out: List[Dict[str, Any]] = []
    for it in rows:
        if not isinstance(it, dict):
            continue
        sid = str(it.get("id") or "")
        ctime = int(it.get("ctime") or 0)
        title = str(it.get("title") or "").strip()
        content = str(it.get("content") or it.get("brief") or "").strip()
        if not sid or (not title and not content):
            continue
        lvl = str(it.get("level") or "").strip().upper()
        stocks = it.get("stock_list") if isinstance(it.get("stock_list"), list) else []
        out.append({
            "source": "cls",
            "source_id": sid,
            "source_ts": ctime or int(time.time()),
            "title": title,
            "content": content,
            "url": f"https://www.cls.cn/detail/{sid}",
            "source_level": lvl,
            "stocks_list": stocks,
        })
    return out


def _fetch_em_kuaixun(limit: int = 50) -> List[Dict[str, Any]]:
    """拉取东方财富 7×24 快讯公开流（无需登录，失败返回空列表）。"""
    url = (
        "https://np-listapi.eastmoney.com/comm/web/getFastNewsList?"
        f"client=web&biz=web_724&fastColumn=102&sortEnd=&pageSize={limit}&req_trace={int(time.time() * 1000)}"
    )
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
        "Referer": "https://kuaixun.eastmoney.com/",
    }
    doc = _http_json(url, headers, timeout=10.0)
    rows = (((doc or {}).get("data") or {}).get("fastNewsList") or [])
    out: List[Dict[str, Any]] = []
    for it in rows:
        if not isinstance(it, dict):
            continue
        sid = str(it.get("code") or "")
        title = str(it.get("title") or "").strip()
        content = str(it.get("summary") or title).strip()
        show_t = str(it.get("showTime") or "").strip()
        ts = int(time.time())
        if show_t:
            try:
                ts = int(dt.datetime.strptime(show_t[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ_SH).timestamp())
            except ValueError:
                pass
        if not sid or (not title and not content):
            continue
        stocks = it.get("stockList") if isinstance(it.get("stockList"), list) else []
        out.append({
            "source": "em",
            "source_id": sid,
            "source_ts": ts,
            "title": title,
            "content": content,
            "url": f"https://finance.eastmoney.com/a/{sid}.html",
            "source_level": "B",
            "stocks_list": stocks,
        })
    return out


def _load_stock_names(data_dir: Path) -> Dict[str, str]:
    p = data_dir / "stock_names.json"
    if not p.is_file():
        return {}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        names = doc.get("names")
        return {str(k).zfill(6): str(v) for k, v in names.items()} if isinstance(names, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _extract_stocks(item: Dict[str, Any], names_map: Dict[str, str]) -> Tuple[List[Dict[str, str]], str, str]:
    found: Dict[str, str] = {}
    for st in item.get("stocks_list") or []:
        if isinstance(st, dict):
            raw_c = str(st.get("StockID") or st.get("code") or st.get("stock_id") or "")
            m = _CODE6_RE.search(raw_c)
            if m:
                c6 = m.group(1)
                found[c6] = str(st.get("name") or st.get("stock_name") or names_map.get(c6) or c6)
        elif isinstance(st, str):
            m = _CODE6_RE.search(st)
            if m:
                c6 = m.group(1)
                found[c6] = names_map.get(c6, c6)
    txt = (item.get("title") or "") + " " + (item.get("content") or "")
    for m in _CODE6_RE.finditer(txt):
        c6 = m.group(1)
        if c6 in names_map and c6 not in found:
            found[c6] = names_map[c6]
    stocks_list = [{"code": c, "name": n} for c, n in list(found.items())[:10]]
    codes_str = " ".join(x["code"] for x in stocks_list)
    names_str = " ".join(x["name"] for x in stocks_list)
    return stocks_list, codes_str, names_str


def install_news_ingest_shim(ws_dir: Path, log=print) -> None:
    """仅在独立便携工作区（非 OH-WorkSpace 生产仓）安装轻量化 news_ingest 垫片。"""
    ws = Path(ws_dir).expanduser().resolve()
    if (ws / "projects" / "panel-v2").is_dir():
        return  # 生产 OH-WorkSpace 绝不动
    proj = ws / "projects" / "news-events"
    runner_path = proj / "run_ingest.py"
    main_path = proj / "news_events" / "__main__.py"
    if runner_path.is_file() and main_path.is_file():
        try:
            if "PYTHONPATH" in runner_path.read_text(encoding="utf-8"):
                return
        except Exception:  # noqa: BLE001
            pass
    pkg = proj / "news_events"
    pkg.mkdir(parents=True, exist_ok=True)
    runner_code = (
        "# -*- coding: utf-8 -*-\n"
        "\"\"\"独立便携版快讯抓取垫片（转发至 app/tools/data_sources/build_news.py，兼容外部数据包目录）。\"\"\"\n"
        "from __future__ import annotations\n"
        "import os, subprocess, sys\n"
        "from pathlib import Path\n\n"
        "def _find_build_news(ws: Path) -> Path:\n"
        "    candidates = [\n"
        "        ws / 'app' / 'tools' / 'data_sources' / 'build_news.py',\n"
        "        ws / 'tools' / 'data_sources' / 'build_news.py',\n"
        "    ]\n"
        "    for raw in os.environ.get('PYTHONPATH', '').split(os.pathsep):\n"
        "        p = raw.strip()\n"
        "        if p:\n"
        "            candidates.append(Path(p) / 'tools' / 'data_sources' / 'build_news.py')\n"
        "    for cand in candidates:\n"
        "        if cand.is_file():\n"
        "            return cand\n"
        "    return candidates[0]\n\n"
        "def main() -> int:\n"
        "    ws = Path(os.environ.get('PANEL_V2_WS') or Path(__file__).resolve().parents[2])\n"
        "    data_dir = Path(os.environ.get('PANEL_V2_DATA_DIR') or (ws / 'data'))\n"
        "    script = _find_build_news(ws)\n"
        "    cmd = [sys.executable, '-X', 'utf8', str(script), '--ws', str(ws), '--data-dir', str(data_dir)]\n"
        "    return subprocess.run(cmd).returncode\n\n"
        "if __name__ == '__main__':\n"
        "    raise SystemExit(main())\n"
    )
    runner_path.write_text(runner_code, encoding="utf-8")
    (pkg / "__init__.py").write_text("# standalone news_events shim\n", encoding="utf-8")
    main_path.write_text(
        "from pathlib import Path\nimport runpy\n"
        "runpy.run_path(str(Path(__file__).resolve().parents[1] / 'run_ingest.py'), run_name='__main__')\n",
        encoding="utf-8",
    )
    log(f"[news] 已安装便携版快讯拉取垫片：{proj}")


def ensure_event_ledger_dir(ws_dir: Path) -> None:
    ev_dir = Path(ws_dir) / "夏天-activity" / "事件台账"
    ev_dir.mkdir(parents=True, exist_ok=True)


def build_news_db(
    ws_dir: Path,
    data_dir: Path,
    panel_dir: Optional[Path] = None,
    *,
    offline: bool = False,
    install_shim: bool = False,
    dry_run: bool = False,
    log=print,
) -> Dict[str, Any]:
    t0 = time.time()
    ws = Path(ws_dir).expanduser().resolve()
    ddir = Path(data_dir).expanduser().resolve()
    pdir = Path(panel_dir).expanduser().resolve() if panel_dir else (ddir / "panel")
    now = _now_sh()
    asof = now.strftime("%Y-%m-%d %H:%M:%S")
    run_id = "standalone_" + now.strftime("%Y%m%d_%H%M%S")
    names_map = _load_stock_names(ddir)

    items: List[Dict[str, Any]] = []
    source_results: Dict[str, Tuple[str, int, str]] = {}
    if not offline:
        for src_name, fn in (("cls", _fetch_cls_telegraph), ("em", _fetch_em_kuaixun)):
            try:
                got = fn(50)
                items.extend(got)
                source_results[src_name] = ("ok", len(got), "")
            except Exception as exc:  # noqa: BLE001
                source_results[src_name] = ("error", 0, f"{type(exc).__name__}: {exc}")

    # 离线或外网全超时兜底：至少写一条本地市场状态摘要，保证库表非空可读
    if not items:
        d8 = now.strftime("%Y%m%d")
        items.append({
            "source": "cls",
            "source_id": f"local_{d8}",
            "source_ts": int(now.timestamp()),
            "title": f"【本地快讯初始化】{now.strftime('%Y-%m-%d')} 快讯库已就绪",
            "content": "当前网络未拉到外部快讯流或处于离线模式；联网后点击页面「重试拉取」即可实时同步财联社/东方财富 7×24 电报。",
            "url": "",
            "source_level": "B",
            "stocks_list": [],
        })
        source_results.setdefault("cls", ("ok", 1, "local_fallback"))

    if dry_run:
        log(f"[news] dry-run：抓取 {len(items)} 条，未落盘")
        return {"ok": True, "fetched": len(items), "inserted": 0}

    news_db = ddir / "news" / "news.db"
    news_db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(news_db), timeout=15.0)
    inserted = 0
    try:
        con.execute("PRAGMA journal_mode=WAL")
        for sql in SCHEMA_SQL:
            con.execute(sql)

        for it in items:
            uid = f"{it['source']}:{it['source_id']}"
            ts = int(it["source_ts"])
            dt_obj = dt.datetime.fromtimestamp(ts, TZ_SH)
            d8 = dt_obj.strftime("%Y%m%d")
            hm = dt_obj.strftime("%H:%M")
            stocks_list, codes_str, names_str = _extract_stocks(it, names_map)
            u_code, u_reason = _classify_usability(it["title"], it["content"], it["source_level"], bool(stocks_list))
            nt = _norm_title(it["title"] or it["content"][:30])

            cur = con.execute(
                """INSERT OR IGNORE INTO news_raw
                   (uid, source, source_id, source_ts, trade_date, time_text, fetched_at,
                    parse_warn, title, content, url, source_level, source_sort,
                    stocks_json, stock_codes, stock_names, raw_json, first_run_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    uid, it["source"], str(it["source_id"]), ts, d8, hm, asof,
                    0, it["title"], it["content"], it["url"], it["source_level"], str(ts),
                    json.dumps(stocks_list, ensure_ascii=False), codes_str, names_str, "{}", run_id,
                ),
            )
            if cur.rowcount > 0:
                inserted += 1
            con.execute(
                """INSERT OR REPLACE INTO news_tag
                   (uid, norm_title, usability, usability_reason, flags, rule_version, tagged_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (uid, nt, u_code, u_reason, "[]", "standalone_v1", asof),
            )
            gkey = hashlib.md5(f"{d8}:{nt or uid}".encode("utf-8")).hexdigest()[:16]
            con.execute(
                """INSERT OR IGNORE INTO news_group
                   (group_key, norm_title, first_uid, first_source_ts, member_count, created_at)
                   VALUES (?,?,?,?,1,?)""",
                (gkey, nt, uid, ts, asof),
            )
            gid_row = con.execute("SELECT group_id FROM news_group WHERE group_key=?", (gkey,)).fetchone()
            if gid_row:
                con.execute(
                    "INSERT OR IGNORE INTO news_group_member (uid, group_id, added_at) VALUES (?,?,?)",
                    (uid, gid_row[0], asof),
                )

        con.execute(
            """UPDATE news_group SET member_count = (
                 SELECT COUNT(*) FROM news_group_member m WHERE m.group_id = news_group.group_id
               )"""
        )

        now_ts = int(now.timestamp())
        for src_name, (st, cnt, err) in source_results.items():
            con.execute(
                """INSERT INTO source_state
                   (source, cursor, cursor_ts, status, status_reason, consecutive_failures,
                    last_success_at, last_nonempty_at, last_error_at, last_error, last_run_id, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(source) DO UPDATE SET
                     cursor_ts=excluded.cursor_ts, status=excluded.status,
                     status_reason=excluded.status_reason,
                     consecutive_failures=CASE WHEN excluded.status='ok' THEN 0 ELSE source_state.consecutive_failures + 1 END,
                     last_success_at=COALESCE(excluded.last_success_at, source_state.last_success_at),
                     last_nonempty_at=COALESCE(excluded.last_nonempty_at, source_state.last_nonempty_at),
                     last_error_at=COALESCE(excluded.last_error_at, source_state.last_error_at),
                     last_error=excluded.last_error, last_run_id=excluded.last_run_id,
                     updated_at=excluded.updated_at""",
                (
                    src_name, str(now_ts), now_ts, st, "standalone" if st == "ok" else err[:120],
                    0 if st == "ok" else 1,
                    asof if st == "ok" else None,
                    asof if cnt > 0 else None,
                    asof if st != "ok" else None,
                    err[:200] if err else None, run_id, asof,
                ),
            )
            con.execute(
                """INSERT OR REPLACE INTO run_log
                   (run_id, source, started_at, finished_at, mode, status, pages, fetched, inserted, dup, requests, error, note)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (run_id, src_name, asof, asof, "standalone", st, 1, cnt, inserted, max(0, cnt - inserted), 1, err[:200] or None, "build_news.py"),
            )
        con.commit()
    finally:
        con.close()

    # 同步确保 focus_levels.json 与 事件台账目录存在
    focus_path = pdir / "focus_levels.json"
    if not focus_path.is_file():
        wl_path = pdir / "watchlist.json"
        focus_items: List[Dict[str, Any]] = []
        if wl_path.is_file():
            try:
                wl = json.loads(wl_path.read_text(encoding="utf-8"))
                for it in (wl.get("items") or []):
                    if isinstance(it, dict) and it.get("code"):
                        focus_items.append({"code": str(it["code"]), "name": str(it.get("name") or it["code"]), "source": "watchlist"})
            except Exception:  # noqa: BLE001
                pass
        focus_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = focus_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({
            "meta": {"schema_version": "1.0.0", "document_type": "focus_levels", "generated_at": asof, "producer": "tools/data_sources/build_news.py"},
            "date": now.strftime("%Y-%m-%d"),
            "items": focus_items,
        }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, focus_path)

    ensure_event_ledger_dir(ws)
    if install_shim:
        install_news_ingest_shim(ws, log=log)

    log(f"[news] 完成（{time.time() - t0:.1f}s）：抓取 {len(items)} 条，新入库 {inserted} 条 -> {news_db}")
    return {"ok": True, "fetched": len(items), "inserted": inserted}


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="独立便携版快讯库采集器")
    ap.add_argument("--ws", default=str(WS_DEFAULT), help="工作区根目录")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT), help="数据目录")
    ap.add_argument("--panel-dir", default=None, help="面板目录（默认 <data-dir>/panel）")
    ap.add_argument("--offline", action="store_true", help="离线模式（仅初始化库与兜底记录）")
    ap.add_argument("--install-shim", action="store_true", help="在独立便携目录安装 news_ingest 垫片")
    ap.add_argument("--dry-run", action="store_true", help="只拉不写盘")
    args = ap.parse_args(argv)

    ws = Path(args.ws).expanduser().resolve()
    ddir = Path(args.data_dir).expanduser().resolve()
    pdir = Path(args.panel_dir).expanduser().resolve() if args.panel_dir else (ddir / "panel")
    build_news_db(ws, ddir, pdir, offline=args.offline, install_shim=args.install_shim, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
