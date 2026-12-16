# -*- coding: utf-8 -*-
"""watchlist 存储、缓存与文档规整基础设施。"""
from __future__ import annotations

import contextlib, os, re, threading, time
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple
from fastapi import HTTPException

from app.core.contract import get_sim_context as _core_get_sim_context, is_replay as _core_is_replay
from app.shared.values import now_str
from app.shared.watchlist_groups import item_groups as _wl_item_groups, sync_item_groups as _wl_sync_item_groups

PANEL, PANEL_QUOTES = "watchlist", "watchlist_quotes"
WATCH_GROUP_DEFAULT, WATCH_GROUP_DEFAULT_NAME = {"stock": "stock_default", "sector": "sector_default"}, {"stock": "自选", "sector": "板块"}
WATCH_GROUP_HOLDINGS_ID, WATCH_GROUP_HOLDINGS_NAME = "stock_holdings", "持仓"
CACHE_TTL_S, DB_TTL_S, EOD_BATCH_TTL_S, PAYLOAD_TTL_S = 60.0, 900.0, 60.0, 6.0
_WATCH_LOCK, _CACHE_LOCK, _DISK_LOCK = threading.Lock(), threading.Lock(), threading.Lock()
_CACHE: Dict[str, Tuple[float, Any]] = {}
_DISK_NAME, _DISK_VERSION, _DISK_RECHECK_S, _DISK_DBS, _MISS = "watchlist_enrich_cache", 1, 30.0, ("amv_board.db", "ths_board.db", "buy_signal.db"), object()
_DISK: Dict[str, Any] = {"owner": None, "loaded": False, "stamps": {}, "items": {}, "dirty": False, "next_check": 0.0}
_NAME_BAD = re.compile(r"^[\s?？\ufffd]*$")
_GLOBAL_INDEX_FALLBACK: Dict[str, str] = {
    "^N225": "日经225", "^KS11": "韩国KOSPI", "NQ=F": "纳指期货", "^IXIC": "纳斯达克", "^GSPC": "标普500", "^DJI": "道琼斯", "^HSI": "恒生指数",
    "A_DJI": "道琼斯", "A_SPX": "标普500", "A_IXIC": "纳斯达克", "A_NDX": "纳斯达克100", "NK0Y": "日经225期指", "C_NQJP": "纳斯达克日本",
    "D_NQKR": "纳斯达克韩国", "A_SOX": "费城半导体", "A_HXC": "金龙中国指数", "CNY0": "富时A50期指", "HSI": "恒生指数", "HZ5017": "恒生科技指数", "B_DAX": "德国DAX",
}
_US_RE, _HK_RE = re.compile(r"^(?:US:([A-Za-z][A-Za-z0-9._-]{0,11})|([A-Za-z][A-Za-z0-9._-]{0,11})\.US)$", re.I), re.compile(r"^(?:HK:(\d{4,5})|(\d{4,5})\.HK)$", re.I)

def _resolve_global_index(code: Any, ctx: Any = None) -> Optional[Dict[str, Any]]:
    if not (raw := str(code or "").strip()):
        return None
    if callable(fn := getattr(getattr(ctx, "quotes", None), "resolve_global_index", None)):
        with contextlib.suppress(Exception):
            if isinstance(hit := fn(raw), dict) and hit.get("code"):
                return hit
    key = re.sub(r"%3[dD]", "=", re.sub(r"%5[eE]", "^", raw)).upper() if "%" in raw else raw.upper()
    if key in _GLOBAL_INDEX_FALLBACK:
        return {"code": key, "name": _GLOBAL_INDEX_FALLBACK[key]}
    if (m := _US_RE.match(raw)) and (tk := (m.group(1) or m.group(2) or "").upper()):
        return {"code": f"{tk}.US", "name": tk, "kind": "美股"}
    if m := _HK_RE.match(raw):
        canon = f"{(m.group(1) or m.group(2) or '').zfill(5)}.HK"
        return {"code": canon, "name": canon, "kind": "港股"}
    return None

_is_global_code = lambda code, ctx=None: _resolve_global_index(code, ctx=ctx) is not None  # noqa: E731
_opt = lambda owner, name, default: getattr(owner, name, default) if owner is not None else default  # noqa: E731
_body_dict = lambda body: body if isinstance(body, dict) else {}  # noqa: E731

def _sim_call(ctx: Any, names: Sequence[str], *args: Any) -> Tuple[bool, Any]:
    for name in (names if (sim := getattr(ctx, "sim", None)) is not None else ()):
        if callable(fn := getattr(sim, name, None)):
            try:
                return True, fn(*args)
            except TypeError:
                if args:
                    with contextlib.suppress(Exception):
                        return True, fn()
            except Exception:  # noqa: BLE001
                pass
    return False, None

_sim_context = lambda ctx=None: (r[1] if (r := _sim_call(ctx, ("current", "get_sim_context")))[0] and r[1] is not None else _core_get_sim_context())  # noqa: E731
_is_sim_replay = lambda ctx=None: bool(r[1]) if (r := _sim_call(ctx, ("is_replay",)))[0] else bool(_core_is_replay())  # noqa: E731
def _sim_scope(ctx: Any = None, granularity: str = "stream") -> str:
    if not _is_sim_replay(ctx):
        return ""
    ok, sc = _sim_call(ctx, ("cache_scope",), granularity)
    if ok and sc and str(sc) != "live":
        return str(sc)
    c = _sim_context(ctx)
    wm, rev = str(getattr(c, "daily_watermark", "") or getattr(c, "as_of_date", "") or ""), int(bool(getattr(c, "reveal", False)))
    return f"replay:d:{wm}:r{rev}" if granularity == "daily" else f"replay:{getattr(c, 'session_id', '') or ''}:{getattr(c, 'as_of_date', '') or ''}:{getattr(c, 'as_of_time', '') or '15:00:00'}:w{wm}:r{rev}"
def _sim_now(ctx: Any = None) -> datetime:
    if not _is_sim_replay(ctx):
        return datetime.now()
    ok, dt = _sim_call(ctx, ("effective_now",))
    if ok and isinstance(dt, datetime):
        return dt
    c = _sim_context(ctx)
    d8, hms = str(getattr(c, "as_of_date", "") or "").replace("-", "")[:8], str(getattr(c, "as_of_time", "") or "15:00:00")
    if len(d8) == 8 and d8.isdigit():
        with contextlib.suppress(ValueError):
            return datetime.strptime(f"{d8} {hms + ':00' if len(hms) == 5 else hms}", "%Y%m%d %H:%M:%S")
    return datetime.now()

_sim_now_str = lambda ctx=None: _sim_now(ctx).strftime("%Y-%m-%d %H:%M:%S") if _is_sim_replay(ctx) else now_str()  # noqa: E731
_scoped_key = lambda key, ctx=None, granularity="stream": f"{sc}|{key}" if (sc := _sim_scope(ctx, granularity=granularity)) else key  # noqa: E731

def _to_ts_code(code: Any, ctx: Any = None) -> Optional[str]:
    if not (s := str(code or "").strip()):
        return None
    if len(s) == 9 and s[6] == "." and s[:6].isdigit() and s[7:].upper() in ("SH", "SZ", "BJ"):
        return s
    if len(s) == 6 and s.isdigit():
        return (s + ".BJ") if (s.startswith("920") or s[0] in ("4", "8")) else ((s + ".SH") if s[0] in ("6", "5", "9") else ((s + ".SZ") if (s[0] in ("0", "2", "3") or s.startswith("15")) else None))
    return str(g["code"]) if (g := _resolve_global_index(s, ctx=ctx)) is not None else None

def _cache_get(key: str, ttl: float = CACHE_TTL_S, ctx: Any = None) -> Tuple[bool, Any]:
    with _CACHE_LOCK:
        hit = _CACHE.get(_scoped_key(key, ctx=ctx))
    return (False, None) if hit is None else ((time.monotonic() - hit[0]) < ttl, hit[1])
def _cache_put(key: str, value: Any, ctx: Any = None) -> None:
    with _CACHE_LOCK:
        if len(_CACHE) > 4096:
            _CACHE.clear()
        _CACHE[_scoped_key(key, ctx=ctx)] = (time.monotonic(), value)
def _cache_lookup(key: str, ttl: float, persist: bool, ctx: Any) -> Tuple[bool, Any]:
    if (res := _cache_get(key, ttl, ctx=ctx))[0]:
        return res
    if persist and not _is_sim_replay(ctx):
        with _DISK_LOCK:
            hit = _DISK["items"].get(key, _MISS)
        if hit is not _MISS:
            _cache_put(key, hit, ctx=ctx)
            return True, hit
    return False, None
_is_cached = lambda key, ttl=DB_TTL_S, persist=True, ctx=None: _cache_lookup(key, ttl, persist, ctx)[0]  # noqa: E731
_chunks = lambda seq, size=400: (seq[i:i + size] for i in range(0, len(seq), size))  # noqa: E731
def _store_cached(key: str, value: Any, persist: bool = True, ctx: Any = None) -> None:
    _cache_put(key, value, ctx=ctx)
    if persist and not _is_sim_replay(ctx):
        with _DISK_LOCK:
            if len(_DISK["items"]) > 8192:
                _DISK["items"].clear()
            _DISK["items"][key], _DISK["dirty"] = value, True
def _cached(key: str, build: Callable[[], Any], ttl: float = CACHE_TTL_S, persist: bool = False, ctx: Any = None) -> Any:
    if (res := _cache_lookup(key, ttl, persist, ctx))[0]:
        return res[1]
    _store_cached(key, val := build(), persist=persist, ctx=ctx)
    return val
def _reset_cache(prefix: str = "") -> None:
    with _CACHE_LOCK:
        for k in (list(_CACHE) if not prefix else [x for x in _CACHE if x.startswith(prefix)]):
            _CACHE.pop(k, None)
    with _DISK_LOCK:
        _DISK["next_check"] = 0.0
def _reset_disk_state() -> None:
    with _DISK_LOCK:
        _DISK.update(owner=None, loaded=False, stamps={}, items={}, dirty=False, next_check=0.0)
@contextlib.contextmanager
def _db(ctx: Any, name: str) -> Iterator[Optional[Any]]:
    conn = None
    if callable(getattr(ctx, "db_read", None)):
        with contextlib.suppress(Exception):
            conn = ctx.db_read(name)
    try:
        yield conn
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()
def _rows(conn: Any, sql: str, params: Sequence[Any] = ()) -> List[Tuple[Any, ...]]:
    return [] if (cur := conn.execute(sql, tuple(params))).description is None else [tuple(r) for r in cur.fetchall()]

def _db_stamps(ctx: Any) -> Dict[str, List[int]]:
    out: Dict[str, List[int]] = {}
    for name in _DISK_DBS:
        with _db(ctx, name) as conn:
            try:
                if conn is None or not ((rows := _rows(conn, "PRAGMA database_list")) and len(rows[0]) >= 3 and rows[0][2]):
                    return {}
                st = os.stat(str(rows[0][2]))
                out[name] = [int(st.st_mtime_ns), int(st.st_size)]
            except Exception:  # noqa: BLE001
                return {}
    return out

def _disk_ensure(ctx: Any, owner: Any = None) -> None:
    if _is_sim_replay(ctx):
        return
    cid, ver = id(ctx), _opt(owner, "_DISK_VERSION", _DISK_VERSION)
    if _DISK["loaded"] and _DISK["owner"] == cid and time.monotonic() < float(_DISK["next_check"] or 0):
        return
    with _DISK_LOCK:
        if _DISK["loaded"] and _DISK["owner"] == cid and time.monotonic() < float(_DISK["next_check"] or 0):
            return
        stamps, _DISK["next_check"] = _db_stamps(ctx), time.monotonic() + _DISK_RECHECK_S
        if not stamps:
            _DISK.update(owner=cid, loaded=True, stamps={}, items={}, dirty=False)
            return
        if _DISK["loaded"] and _DISK["owner"] == cid and _DISK["stamps"] == stamps:
            return
        doc: Any = None
        with contextlib.suppress(Exception):
            doc = ctx.json_read(_DISK_NAME)
        usable = isinstance(doc, dict) and doc.get("version") == ver and doc.get("stamps") == stamps and isinstance(doc.get("items"), dict)
        _DISK.update(owner=cid, loaded=True, stamps=stamps, items=dict(doc["items"]) if usable else {}, dirty=not usable)

def _disk_flush(ctx: Any, owner: Any = None) -> None:
    if _is_sim_replay(ctx):
        return
    with _DISK_LOCK:
        if not _DISK["dirty"] or _DISK["owner"] != id(ctx):
            return
        payload = {"version": _opt(owner, "_DISK_VERSION", _DISK_VERSION), "stamps": _DISK["stamps"], "written_at": now_str(), "items": dict(_DISK["items"])}
        _DISK["dirty"] = False
    try:
        ctx.misc_write(_DISK_NAME, payload)
        with contextlib.suppress(Exception):
            ctx.logger.info("enrich cache flush: %d items", len(payload["items"]))
    except Exception:  # noqa: BLE001
        with _DISK_LOCK:
            _DISK["dirty"] = True

def _read_doc(ctx: Any, strict: bool) -> Dict[str, Any]:
    if not callable(getattr(ctx, "panel_json", None)):
        raise HTTPException(status_code=500, detail="ctx.panel_json 不可用")
    try:
        doc = ctx.panel_json(PANEL)
    except FileNotFoundError:
        return {}
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail=f"watchlist 未在插件清单声明：{exc}")
    except Exception as exc:  # noqa: BLE001
        if strict:
            raise HTTPException(status_code=503, detail=f"watchlist 读取失败，拒绝写入（防覆盖）：{type(exc).__name__}: {exc}")
        return {}
    if isinstance(doc, dict):
        return doc
    if strict:
        raise HTTPException(status_code=503, detail="watchlist 顶层不是对象，拒绝写入")
    return {}
_read_doc_lenient, _read_doc_for_write = (lambda ctx: _read_doc(ctx, False)), (lambda ctx: _read_doc(ctx, True))  # noqa: E731
def _write_doc(ctx: Any, payload: Dict[str, Any]) -> None:
    if not callable(getattr(ctx, "panel_write", None)):
        raise HTTPException(status_code=500, detail="ctx.panel_write 不可用")
    try:
        ctx.panel_write(PANEL, payload)
    except PermissionError as exc:
        raise HTTPException(status_code=500, detail=f"watchlist 未在 data.write 声明：{exc}")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"watchlist 写入失败：{exc}")
    _reset_cache(_scoped_key("payload:", ctx=ctx))
def _read_panel_opt(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    if callable(getattr(ctx, "panel_json", None)):
        with contextlib.suppress(Exception):
            return data if isinstance(data := ctx.panel_json(name), dict) else None
    return None
def _safe_int(val: Any, default: int) -> int:
    with contextlib.suppress(TypeError, ValueError):
        return int(val)
    return default
_legacy_holdings_group_ids = lambda doc: {gid for it in (doc.get("groups") if isinstance(doc, dict) and isinstance(doc.get("groups"), list) else ()) if isinstance(it, dict) and (gid := str(it.get("id") or "").strip()) and gid != WATCH_GROUP_HOLDINGS_ID and str(it.get("kind") or "stock") == "stock" and str(it.get("name") or "").strip() == WATCH_GROUP_HOLDINGS_NAME}  # noqa: E731

def _groups_of(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw, legacy_ids, out, seen = (doc.get("groups") if isinstance(doc, dict) else None), _legacy_holdings_group_ids(doc), [], set()
    for idx, it in enumerate(raw if isinstance(raw, list) else ()):
        if not isinstance(it, dict) or not (gid := str(it.get("id") or "").strip()) or (kind := str(it.get("kind") or "stock")) not in ("stock", "sector") or gid in legacy_ids or gid in seen:
            continue
        seen.add(gid)
        out.append({**it, "id": gid, "name": WATCH_GROUP_HOLDINGS_NAME if gid == WATCH_GROUP_HOLDINGS_ID else str(it.get("name") or gid), "kind": "stock" if gid == WATCH_GROUP_HOLDINGS_ID else kind, "order": _safe_int(it.get("order"), idx)})
    for gid, name, kind, order in ((WATCH_GROUP_HOLDINGS_ID, WATCH_GROUP_HOLDINGS_NAME, "stock", -1), (WATCH_GROUP_DEFAULT["stock"], WATCH_GROUP_DEFAULT_NAME["stock"], "stock", 0), (WATCH_GROUP_DEFAULT["sector"], WATCH_GROUP_DEFAULT_NAME["sector"], "sector", 100)):
        if gid not in seen:
            out.append({"id": gid, "name": name, "kind": kind, "order": order})
    return sorted(out, key=lambda g: (g.get("order", 0), g["id"]))

def _items_of(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    if not isinstance(raw := (doc.get("items") if isinstance(doc, dict) else None), list):
        return []
    legacy_ids, gids, out = _legacy_holdings_group_ids(doc), [g["id"] for g in _groups_of(doc)], []
    for idx, it in enumerate(raw):
        if not isinstance(it, dict) or not (code := str(it.get("code") or it.get("ts_code") or "").strip()):
            continue
        row = {**it, "kind": k if (k := str(it.get("kind") or "stock")) in ("stock", "sector") else "stock", "code": code, "name": str(it.get("name") or ""), "added_at": str(it.get("added_at") or ""), "order": _safe_int(it.get("order"), idx)}
        gs, raw_g = _wl_item_groups(row, valid_gids=gids, legacy_holdings_ids=legacy_ids), str(it.get("group") or "").strip()
        gid = WATCH_GROUP_HOLDINGS_ID if (legacy_ids and raw_g in legacy_ids) else raw_g
        _wl_sync_item_groups(row, gs, primary=gid if gid in gs else gs[0])
        out.append(row)
    return sorted(out, key=lambda x: (x.get("order", 0), x.get("added_at", "")))

def _save(ctx: Any, doc: Dict[str, Any], items: List[Dict[str, Any]], groups: List[Dict[str, Any]]) -> Dict[str, Any]:
    valid_ids, ordered = [g["id"] for g in groups], sorted(items, key=lambda x: (x.get("order", 0), x.get("added_at", "")))
    for i, item in enumerate(ordered):
        item["order"] = i
        gs, gid = _wl_item_groups(item, valid_gids=valid_ids), str(item.get("group") or "").strip()
        _wl_sync_item_groups(item, gs, primary=gid if gid in gs else gs[0])
    meta_src = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    payload = {**doc, "meta": {**meta_src, "schema_version": meta_src.get("schema_version") or "1.0.0", "document_type": meta_src.get("document_type") or "watchlist", "updated_at": _sim_now_str(ctx), "source": "server"}, "groups": groups, "items": ordered}
    _write_doc(ctx, payload)
    return payload

def _search_index(ctx: Any) -> Tuple[Dict[str, str], Dict[str, str]]:
    if callable(getattr(ctx, "json_read", None)):
        with contextlib.suppress(Exception):
            if isinstance(data := ctx.json_read("stock_names"), dict):
                return (data["names"] if isinstance(data.get("names"), dict) else {}, data["etfs"] if isinstance(data.get("etfs"), dict) else {})
    return {}, {}

def _resolve_name(ctx: Any, code: str, raw: Any, tables: Optional[Tuple[Dict[str, str], Dict[str, str]]] = None) -> str:
    nm, g = str(raw or "").strip(), _resolve_global_index(code, ctx=ctx)
    if nm and not _NAME_BAD.match(nm):
        return str(g["name"]).strip() if (g and g.get("name") and nm.upper() == str(g.get("code") or code).strip().upper()) else nm
    if g and g.get("name"):
        return str(g["name"]).strip()
    names, etfs = tables if tables is not None else _search_index(ctx)
    c6 = str(code or "").split(".")[0].strip().upper()
    return str(names.get(c6) or names.get(c6.lower()) or etfs.get(c6) or "").strip() or nm or c6

_name_or_lookup = lambda ctx, code, name: _resolve_name(ctx, code, name)  # noqa: E731
