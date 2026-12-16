# -*- coding: utf-8 -*-
"""板块骨架取数 · 同花顺 REST（90 个二级 / 230 个三级 / 概念 / 宽基成分 → ths_board.db）。"""
from __future__ import annotations

import argparse, json, os, shutil, sqlite3, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from . import _util as _u
except ImportError:
    import _util as _u

ROOT, WS, DATA_DIR_DEFAULT = _u.ROOT, _u.default_ws(), _u.default_data_dir()
DDL, STOCK_RE = _u.THS_BOARD_DDL, _u.STOCK_RE
CACHE_DIR = Path(__file__).resolve().parent / "_out" / "ths_cache"
BASE, IDX_PREFIX = "https://fuyao.aicubes.cn", "/api/a-share-index"
CATALOG_PATH, CONS_PATH = IDX_PREFIX + "/catalog/ths-index-list", IDX_PREFIX + "/constituents/ths-stock-list"
PREFIX_L2, PREFIX_L3, PREFIX_CONCEPT, PREFIX_INDUSTRY = "881", "884", ("885", "886"), ("881", "884")
SW_LEVEL_L2, SW_LEVEL_L3, EXPECT_L2, EXPECT_L3 = 2, 3, 90, 230
PRESERVE_L1_SRC = ("sw", "child-vote", "parent")
FETCH_SLEEP, RETRIES, CONSEC_FAIL_LIMIT, CACHE_KEEP_DAYS, TIMEOUT = 0.1, 4, 5, 7, 30
BROAD_INDICES: Tuple[Tuple[str, str], ...] = (
    ("000001.SH", "上证综指"), ("399001.SZ", "深证成指"), ("399006.SZ", "创业板指"), ("000688.SH", "科创50"),
    ("000300.SH", "沪深300"), ("000905.SH", "中证500"), ("000852.SH", "中证1000"), ("000016.SH", "上证50"),
    ("899050.BJ", "北证50"), ("000510.CSI", "中证A500"), ("399303.SZ", "国证2000"),
)
ERRORS: List[Dict[str, str]] = []

class ThsError(RuntimeError):
    """取数/口径类错误（消息中不得出现 Key）。"""
def _err(stage: str, msg: str) -> None:
    ERRORS.append({"stage": stage, "msg": msg})
    _u.log(f"  [err:{stage}] {msg}")
def _extract_key(raw: str) -> Optional[str]:
    raw = (raw or "").strip().lstrip("\ufeff")
    if not raw:
        return None
    if raw.startswith("{"):
        try:
            data = json.loads(raw)
        except Exception:  # noqa: BLE001
            return None
        hdrs = {str(k).strip().lower(): v for k, v in (data.get("headers") or {}).items()}
        for src, names in ((hdrs, ("x-api-key", "x-api_key", "apikey", "api-key")), (data, ("api_key", "apikey", "key", "x-api-key"))):
            for nm in names:
                if src.get(nm):
                    return str(src[nm]).strip()
        return None
    return raw.splitlines()[0].strip().strip('"').strip("'").strip() or None

def resolve_key(key_file: Optional[str]) -> Tuple[Optional[str], str]:
    if key_file:
        p = Path(key_file).expanduser()
        if not p.is_file():
            return None, f"--key-file 不存在：{p}"
        key = _extract_key(p.read_text(encoding="utf-8-sig", errors="replace"))
        return (key, f"--key-file {p}") if key else (None, f"--key-file 未解析出 Key（{p}）")
    env = os.environ.get("HITHINK_KEY", "").strip()
    return (env, "环境变量 HITHINK_KEY") if env else (None, "未提供 --key-file 或 HITHINK_KEY")
def _http_get(path: str, params: Dict[str, Any], key: str) -> Dict[str, Any]:
    req = urllib.request.Request(BASE + path + "?" + urllib.parse.urlencode(params), headers={"X-api-key": key, "Accept": "application/json"})
    last = ""
    for attempt in range(RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}"
            if exc.code in (401, 403):
                raise ThsError(f"{path} 鉴权失败（HTTP {exc.code}）") from None
        except Exception as exc:  # noqa: BLE001
            last = f"{type(exc).__name__}: {exc}"
        else:
            if isinstance(payload, dict) and payload.get("code") == 0:
                return payload
            if isinstance(payload, dict):
                raise ThsError(f"{path} 业务错误 code={payload.get('code')} msg={payload.get('message')}")
            last = "响应不是 JSON 对象"
        if attempt + 1 < RETRIES:
            time.sleep(1.5 * (attempt + 1))
    raise ThsError(f"{path} 连续 {RETRIES} 次失败：{last}")

def _cached_get(path: str, params: Dict[str, Any], name: str, key: str, force: bool) -> Tuple[Dict[str, Any], bool]:
    p = CACHE_DIR / datetime.now().strftime("%Y-%m-%d") / f"{name}.json"
    if p.is_file() and not force and (cached := _u.read_json_safe(p)) is not None:
        return cached, True
    payload = _http_get(path, params, key)
    time.sleep(FETCH_SLEEP)
    _u.write_json_atomic(p, payload, compact=True)
    return payload, False

def _prune_cache(keep_days: int = CACHE_KEEP_DAYS) -> int:
    if not CACHE_DIR.is_dir():
        return 0
    cutoff, removed = datetime.now() - timedelta(days=keep_days), 0
    for d in CACHE_DIR.iterdir():
        try:
            if d.is_dir() and datetime.strptime(d.name, "%Y-%m-%d") < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                removed += 1
        except ValueError:
            pass
    return removed
def parse_catalog(payload: Dict[str, Any]) -> List[Dict[str, str]]:
    return [{"code": c, "name": str((it or {}).get("name") or "").strip()}
            for it in (((payload or {}).get("data") or {}).get("item") or []) if (c := str((it or {}).get("thscode") or "").strip())]
def build_tree(items: Sequence[Dict[str, str]]) -> List[Dict[str, Any]]:
    tree, cur = [], None
    for it in items:
        num = it["code"].split(".")[0]
        if num.startswith(PREFIX_L2):
            cur = {"code": it["code"], "name": it["name"], "children": []}
            tree.append(cur)
        elif num.startswith(PREFIX_L3):
            if cur is None:
                raise ThsError(f"三级行业出现在二级之前：{it['code']}")
            cur["children"].append(it)
        else:
            raise ThsError(f"未知行业段位代码：{it['code']}")
    return tree

def parse_constituents(payload: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    seen, good, bad = set(), [], []
    for it in (((payload or {}).get("data") or {}).get("item") or []):
        t = str((it or {}).get("ticker") or "").strip()
        if STOCK_RE.match(t):
            if t not in seen:
                seen.add(t)
                good.append(t)
        else:
            bad.append(t or "<空>")
    return good, bad
def fetch_members(code: str, label: str, key: str, force: bool, stats: Dict[str, Any]) -> Optional[List[str]]:
    try:
        payload, cached = _cached_get(CONS_PATH, {"thscode": code}, "cons_" + code.replace(".", "_"), key, force)
    except ThsError as exc:
        stats["fail"], stats["streak"] = stats["fail"] + 1, stats["streak"] + 1
        stats["failed"].append(code)
        _err("cons", f"{label} {code} 成分失败：{exc}")
        if stats["streak"] >= CONSEC_FAIL_LIMIT:
            raise ThsError(f"连续 {CONSEC_FAIL_LIMIT} 个板块失败，中止") from None
        return None
    stats["streak"], stats["cached"] = 0, stats["cached"] + int(cached)
    good, bad = parse_constituents(payload)
    if bad:
        stats["bad"] += len(bad)
        stats["bad_samples"].extend(bad[:3])
    if not good:
        stats["empty"] += 1
        _err("cons", f"{label} {code} 成分为空，跳过")
        return None
    return good

def write_db(path: Path, boards: Dict[str, Dict[str, Any]], board_members: Dict[str, List[str]], concepts: Sequence[Dict[str, Any]], concept_members: Dict[str, List[str]], broad: Sequence[Dict[str, Any]], broad_members: Dict[str, List[str]], scope: Dict[str, bool], now: str) -> Dict[str, Any]:
    con = _u.open_db(path, wal=False, ddl=DDL)
    try:
        try:
            kept = {str(c): (str(l1), str(src)) for c, l1, src in con.execute("SELECT code,l1,l1_src FROM board") if l1 and str(src or "") in PRESERVE_L1_SRC}
        except sqlite3.Error:
            kept = {}
        stats: Dict[str, Any] = {"deleted": {}, "kept_l1": 0}
        for pfx, tag, enabled in ((PREFIX_L2, "board_881", True), (PREFIX_L3, "board_884", bool(scope.get("l3")))):
            if enabled:
                stats["deleted"][tag] = con.execute(f"DELETE FROM board WHERE substr(code,1,3)='{pfx}'").rowcount
                con.execute(f"DELETE FROM board_member WHERE substr(board_code,1,3)='{pfx}'")
        if scope.get("concepts"):
            stats["deleted"]["concept"] = con.execute("DELETE FROM concept WHERE substr(code,1,3) IN ('885','886')").rowcount
            con.execute("DELETE FROM concept_member WHERE substr(concept_code,1,3) IN ('885','886')")
        if scope.get("broad"):
            codes = [b["code"] for b in broad]
            _u.delete_in(con, "broad_index", "code", codes)
            _u.delete_in(con, "broad_index_member", "index_code", codes)
        board_rows = [(c, r["name"], r["level"], *(kept[c] if c in kept else (None, "none")), r["n_members"], now) for c, r in boards.items()]
        stats["kept_l1"] = sum(c in kept for c in boards)
        _u.insert_ths_tables(con, board_rows, board_members, concepts, concept_members, broad, broad_members, now)
        con.commit()
    finally:
        con.close()
    return stats

def verify_db(path: Path, boards: Dict[str, Dict[str, Any]], board_members: Dict[str, List[str]], concepts: Sequence[Dict[str, Any]], concept_members: Dict[str, List[str]], broad: Sequence[Dict[str, Any]], broad_members: Dict[str, List[str]]) -> List[str]:
    con = _u.ro_connect(path)
    try:
        cnt = lambda t, c, xs: con.execute(f"SELECT COUNT(*) FROM {t} WHERE {c} IN ({','.join('?' * len(xs))})", list(xs)).fetchone()[0] if xs else 0
        checks = (("board", cnt("board", "code", list(boards)), len(boards)),
                  ("board_member", cnt("board_member", "board_code", list(board_members)), sum(len(v) for v in board_members.values())),
                  ("concept", cnt("concept", "code", [c["code"] for c in concepts]), len(concepts)),
                  ("concept_member", cnt("concept_member", "concept_code", list(concept_members)), sum(len(v) for v in concept_members.values())),
                  ("broad_index", cnt("broad_index", "code", [b["code"] for b in broad]), len(broad)),
                  ("broad_index_member", cnt("broad_index_member", "index_code", list(broad_members)), sum(len(v) for v in broad_members.values())))
        return [f"{t} 回读 {g} ≠ 写入 {w}" for t, g, w in checks if g != w]
    finally:
        con.close()

def _collect_group(items, label: str, key: str, force: bool, stats: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
    rows, members = [], {}
    for code, name in items:
        if (mem := fetch_members(code, label, key, force, stats)) is not None:
            members[code] = mem
            rows.append({"code": code, "name": name, "n_members": len(mem)})
    return rows, members

def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="build_boards_ths.py", description="板块骨架取数（同花顺 REST → ths_board.db）")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT))
    ap.add_argument("--key-file", default=None)
    for opt in ("--dry-run", "--no-concepts", "--no-l3", "--no-broad", "--force"):
        ap.add_argument(opt, action="store_true")
    args = ap.parse_args(argv)
    t0, data_dir = time.time(), Path(args.data_dir).expanduser().resolve()
    key, why = resolve_key(args.key_file)
    if not key:
        _u.log(f"[build_boards_ths] 缺同花顺 API Key：{why}")
        return 2
    _prune_cache()
    stats: Dict[str, Any] = {"fail": 0, "streak": 0, "failed": [], "cached": 0, "bad": 0, "bad_samples": [], "empty": 0}
    try:
        tree = build_tree(parse_catalog(_cached_get(CATALOG_PATH, {"tag": "industry"}, "catalog_industry", key, args.force)[0]))
    except ThsError as exc:
        _err("catalog", f"行业清单失败：{exc}")
        return _u.report_errors(ERRORS, time.time() - t0, True)
    if not tree:
        _err("catalog", "行业清单为空")
        return _u.report_errors(ERRORS, time.time() - t0, True)
    concepts_meta: List[Dict[str, str]] = []
    if not args.no_concepts:
        try:
            concepts_meta = parse_catalog(_cached_get(CATALOG_PATH, {"tag": "cn_concept"}, "catalog_cn_concept", key, args.force)[0])
        except ThsError as exc:
            _err("catalog", f"概念清单失败：{exc}")
        args.no_concepts = args.no_concepts or not concepts_meta
    boards, board_members = {}, {}
    try:
        for node in tree:
            if (m2 := fetch_members(node["code"], "二级", key, args.force, stats)) is not None:
                boards[node["code"]], board_members[node["code"]] = {"name": node["name"], "level": SW_LEVEL_L2, "n_members": len(m2)}, m2
            if not args.no_l3:
                for ch in node["children"]:
                    if (m3 := fetch_members(ch["code"], "三级", key, args.force, stats)) is not None:
                        boards[ch["code"]], board_members[ch["code"]] = {"name": ch["name"], "level": SW_LEVEL_L3, "n_members": len(m3)}, m3
        if not any(str(c).startswith(PREFIX_L2) for c in boards):
            _err("cons", "无二级行业成分")
            return _u.report_errors(ERRORS, time.time() - t0, True)
        concept_rows, concept_members = ([], {}) if args.no_concepts else _collect_group([(it["code"], it["name"]) for it in concepts_meta], "概念", key, args.force, stats)
        broad_rows, broad_members = ([], {}) if args.no_broad else _collect_group(BROAD_INDICES, "宽基", key, args.force, stats)
    except ThsError as exc:
        _err("cons", str(exc))
        return _u.report_errors(ERRORS, time.time() - t0, True)
    scope, db_path = {"l3": not args.no_l3, "concepts": not args.no_concepts, "broad": not args.no_broad}, data_dir / "ths_board.db"
    if not args.dry_run:
        try:
            write_db(db_path, boards, board_members, concept_rows, concept_members, broad_rows, broad_members, scope, _u.now_str())
        except sqlite3.Error as exc:
            _err("db", f"落库失败：{type(exc).__name__}: {exc}")
            return _u.report_errors(ERRORS, time.time() - t0, True)
        for p in verify_db(db_path, boards, board_members, concept_rows, concept_members, broad_rows, broad_members):
            _err("verify", p)
    _u.log(f"[build_boards_ths] boards={len(boards)} 概念={len(concept_rows)} 宽基={len(broad_rows)} db={db_path}")
    return _u.report_errors(ERRORS, time.time() - t0, False)

if __name__ == "__main__":
    sys.exit(main())
